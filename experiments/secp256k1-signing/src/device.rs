//! Times the work of each participant separately, so that the user's device is charged only for its own part.
use std::{cell::RefCell, collections::VecDeque, future::Future};

use cggmp24::{
  backend::Integer,
  suite::{Secp256k1, SecurityLevel, SecurityLevel128},
  KeyShare, PregeneratedPrimes,
};
use rand_core::OsRng;
use round_based::{
  state_machine::{wrap_protocol, MpcParty, ProceedResult, StateMachine},
  Incoming, MessageDestination, MessageType,
};
use serde_json::{json, Value};
use wasm_bindgen::prelude::*;

use super::{data_to_sign, dkg, evm_signature, execution_id, transfer, PARTICIPANTS};

/// One-way message delays in milliseconds for the calculated waiting times.
const DELAYS: [f64; 4] = [0.0, 20.0, 50.0, 150.0];

#[wasm_bindgen]
extern "C" {
  // Workers have no `window`, but every global scope has `performance`.
  #[wasm_bindgen(js_namespace = performance)]
  fn now() -> f64;

  // Set by worker.js. Without it a panic only shows up as `unreachable`.
  #[wasm_bindgen(js_namespace = self, js_name = reportPanic)]
  fn report_panic(reason: &str);
}

thread_local! {
  static SHARES: RefCell<Vec<KeyShare<Secp256k1>>> = const { RefCell::new(Vec::new()) };
}

#[derive(Clone, Default)]
struct Party {
  own_ms: f64,
  messages_sent: usize,
  messages_received: usize,
  json_bytes_sent: usize,
  json_bytes_received: usize,
  /// When this party would be done if all parties computed at the same time, for each delay.
  clocks: [f64; DELAYS.len()],
}

impl Party {
  fn report(&self) -> Value {
    json!({
      "own_ms": self.own_ms,
      "messages_sent": self.messages_sent,
      "messages_received": self.messages_received,
      "json_bytes_sent": self.json_bytes_sent,
      "json_bytes_received": self.json_bytes_received,
      "done_after_ms_by_one_way_delay": DELAYS.iter().zip(self.clocks)
        .map(|(delay, done)| json!({ "delay_ms": delay, "done_ms": done })).collect::<Vec<_>>(),
    })
  }
}

struct Envelope<M> {
  message: Incoming<M>,
  size: usize,
  sent_at: [f64; DELAYS.len()],
}

/// Runs all parties in turn and returns their outputs with each party's own time.
fn run_timed<'a, S, M, F>(
  setups: Vec<S>,
  size: impl Fn(&M) -> usize,
  mut start: impl FnMut(u16, MpcParty<M>, S) -> F,
) -> (Vec<F::Output>, Vec<Party>)
where
  M: Clone + 'static,
  F: Future + 'a,
{
  let count = setups.len();
  let mut parties = vec![Party::default(); count];
  let mut queues: Vec<VecDeque<Envelope<M>>> = (0..count).map(|_| VecDeque::new()).collect();
  let mut outputs: Vec<Option<F::Output>> = (0..count).map(|_| None).collect();
  let mut waiting = vec![false; count];
  let mut next_id = 0;
  let mut machines: Vec<Box<dyn StateMachine<Output = F::Output, Msg = M> + 'a>> = Vec::new();
  for (setup, i) in setups.into_iter().zip(0u16..) {
    machines.push(Box::new(wrap_protocol(|party| start(i, party, setup))));
  }

  while outputs.iter().any(Option::is_none) {
    let mut progressed = false;
    for i in 0..count {
      while outputs[i].is_none() {
        if waiting[i] {
          let Some(envelope) = queues[i].pop_front() else {
            break;
          };
          for ((clock, sent_at), delay) in parties[i]
            .clocks
            .iter_mut()
            .zip(envelope.sent_at)
            .zip(DELAYS)
          {
            *clock = clock.max(sent_at + delay);
          }
          parties[i].messages_received += 1;
          parties[i].json_bytes_received += envelope.size;
          assert!(machines[i].received_msg(envelope.message).is_ok());
          waiting[i] = false;
        }
        progressed = true;
        let begin = now();
        let step = machines[i].proceed();
        let elapsed = now() - begin;
        parties[i].own_ms += elapsed;
        parties[i]
          .clocks
          .iter_mut()
          .for_each(|clock| *clock += elapsed);
        match step {
          ProceedResult::SendMsg(outgoing) => {
            let size = size(&outgoing.msg);
            parties[i].messages_sent += 1;
            parties[i].json_bytes_sent += size;
            let (recipients, msg_type): (Vec<usize>, _) = match outgoing.recipient {
              MessageDestination::AllParties => (
                (0..count).filter(|other| *other != i).collect(),
                MessageType::Broadcast,
              ),
              MessageDestination::OneParty(other) => (vec![usize::from(other)], MessageType::P2P),
            };
            for recipient in recipients {
              queues[recipient].push_back(Envelope {
                message: Incoming {
                  id: next_id,
                  sender: i as u16,
                  msg_type,
                  msg: outgoing.msg.clone(),
                },
                size,
                sent_at: parties[i].clocks,
              });
              next_id += 1;
            }
          }
          ProceedResult::NeedsOneMoreMessage => waiting[i] = true,
          ProceedResult::Output(output) => outputs[i] = Some(output),
          ProceedResult::Yielded => {}
          ProceedResult::Error(error) => panic!("protocol stopped: {error}"),
        }
      }
    }
    assert!(progressed, "every party waits for a message");
  }
  (outputs.into_iter().map(Option::unwrap).collect(), parties)
}

fn report(parties: &[Party]) -> String {
  json!({
    "device": parties[0].report(),
    "others_own_ms": parties[1..].iter().map(|party| party.own_ms).collect::<Vec<_>>(),
  })
  .to_string()
}

/// Tells the worker why a run stopped.
#[wasm_bindgen]
pub fn device_report_panics() {
  std::panic::set_hook(Box::new(|panic| report_panic(&panic.to_string())));
}

/// Searches for one safe prime of the size that the library requires.
#[wasm_bindgen]
pub fn device_prime() -> String {
  let prime = Integer::generate_safe_prime(&mut OsRng, SecurityLevel128::RSA_PRIME_BITLEN).unwrap();
  serde_json::to_string(&prime).unwrap()
}

/// Creates a temporary two-of-three key. Each argument is a JSON list of four primes, the device's first.
#[wasm_bindgen]
pub fn device_setup(device: String, service: String, recovery: String) -> String {
  let primes: Vec<PregeneratedPrimes<SecurityLevel128>> = [device, service, recovery]
    .into_iter()
    .map(|json| serde_json::from_str(&json).unwrap())
    .collect();
  let cores = dkg();
  let id = execution_id();
  let (outputs, parties) = run_timed(
    primes,
    |message| serde_json::to_vec(message).unwrap().len(),
    |i, party, primes| async move {
      cggmp24::aux_info_gen(cggmp24::ExecutionId::new(&id), i, PARTICIPANTS, primes)
        .start(&mut OsRng, party)
        .await
    },
  );
  let shares = cores
    .into_iter()
    .zip(outputs)
    .map(|(core, auxiliary)| KeyShare::from_parts((core, auxiliary.unwrap())).unwrap())
    .collect();
  SHARES.with(|cell| cell.replace(shares));
  report(&parties)
}

/// The device signs one synthetic Ethereum transfer together with the service, without prepared data.
#[wasm_bindgen]
pub fn device_sign() -> String {
  SHARES.with(|cell| {
    let shares = cell.borrow();
    let quorum = shares.get(..2).expect("device_setup must run first");
    let tx = transfer(1);
    let data = data_to_sign(&tx);
    let id = execution_id();
    let indices: Vec<_> = quorum.iter().map(|share| share.i).collect();
    let indices = &indices;
    let (outputs, parties) = run_timed(
      quorum.iter().collect(),
      |message| serde_json::to_vec(message).unwrap().len(),
      |i, party, share: &KeyShare<Secp256k1>| async move {
        cggmp24::signing(cggmp24::ExecutionId::new(&id), i, indices, share)
          .sign(&mut OsRng, party, &data)
          .await
      },
    );
    for signature in outputs {
      // Recovers the signer and panics unless it is the account of this key.
      evm_signature(quorum, &tx, signature.unwrap());
    }
    report(&parties)
  })
}
