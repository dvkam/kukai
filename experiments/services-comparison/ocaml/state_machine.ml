(* Pure authorization and recovery state machines for P3-07 (DEC-015 / DEC-023).
   STATUS: Source-prepared, Unrun pending pinned OCaml/Gospel/Cameleer/Why3 toolchain. *)

type approval_digest = {
  present : bool;
  chain : int;
  payload : int;
  display_payload : int;
  sim_block : int;
  epoch : int;
  gen : int;
  reviewed_at : int;
  expires_at : int;
  requires_ios : bool;
}

type ios_confirmation = {
  present : bool;
  digest : approval_digest;
  gen : int;
}

type release_record = {
  present : bool;
  chain : int;
  payload : int;
  sim_block : int;
  epoch : int;
  gen : int;
  at_time : int;
  web_was_revoked : bool;
  ios_was_revoked : bool;
  ios_matched : bool;
  ios_gen : int;
}

type signing_state = {
  approval_lifetime : int;
  sim_max_age : int;
  now : int;
  epoch : int;
  gen : int;
  prev_gen : int;
  web_revoked : bool;
  ios_revoked : bool;
  approved_after_revoke : bool;
  req_chain : int;
  req_payload : int;
  req_sim_block : int;
  req_sim_time : int;
  requires_ios : bool;
  approved : approval_digest;
  ios_confirmed : ios_confirmation;
  release_count : int;
  released : release_record;
}

let no_approval =
  {
    present = false;
    chain = 0;
    payload = 0;
    display_payload = 0;
    sim_block = 0;
    epoch = 0;
    gen = 0;
    reviewed_at = 0;
    expires_at = 0;
    requires_ios = false;
  }

let no_ios = { present = false; digest = no_approval; gen = 0 }

let no_release =
  {
    present = false;
    chain = 0;
    payload = 0;
    sim_block = 0;
    epoch = 0;
    gen = 0;
    at_time = 0;
    web_was_revoked = false;
    ios_was_revoked = false;
    ios_matched = false;
    ios_gen = 0;
  }

let signing_init ~approval_lifetime ~sim_max_age ~req_chain ~req_payload
    ~req_sim_block ~requires_ios =
  {
    approval_lifetime;
    sim_max_age;
    now = 0;
    epoch = 1;
    gen = 1;
    prev_gen = 1;
    web_revoked = false;
    ios_revoked = false;
    approved_after_revoke = false;
    req_chain;
    req_payload;
    req_sim_block;
    req_sim_time = 0;
    requires_ios;
    approved = no_approval;
    ios_confirmed = no_ios;
    release_count = 0;
    released = no_release;
  }

let signing_tick s = { s with now = s.now + 1 }

let signing_approve s =
  let approved =
    {
      present = true;
      chain = s.req_chain;
      payload = s.req_payload;
      display_payload = s.req_payload;
      sim_block = s.req_sim_block;
      epoch = s.epoch;
      gen = s.gen;
      reviewed_at = s.now;
      expires_at = s.now + s.approval_lifetime;
      requires_ios = s.requires_ios;
    }
  in
  {
    s with
    approved_after_revoke = s.approved_after_revoke || s.web_revoked;
    approved;
  }

let signing_ios_confirm s =
  {
    s with
    ios_confirmed = { present = true; digest = s.approved; gen = s.gen };
  }

let signing_release s =
  let ios_digest_match = s.ios_confirmed.digest = s.approved in
  if
    s.approved.present
    && s.release_count = 0
    && (not s.web_revoked)
    && s.gen = s.approved.gen
    && s.epoch = s.approved.epoch
    && s.req_chain = s.approved.chain
    && s.req_payload = s.approved.payload
    && s.req_sim_block = s.approved.sim_block
    && s.now >= s.approved.reviewed_at
    && s.now < s.approved.expires_at
    && s.now - s.req_sim_time <= s.sim_max_age
    && ((not s.requires_ios)
        || (s.ios_confirmed.present && (not s.ios_revoked) && ios_digest_match))
  then
    {
      s with
      release_count = s.release_count + 1;
      released =
        {
          present = true;
          chain = s.req_chain;
          payload = s.req_payload;
          sim_block = s.req_sim_block;
          epoch = s.epoch;
          gen = s.gen;
          at_time = s.now;
          web_was_revoked = s.web_revoked;
          ios_was_revoked = s.ios_revoked;
          ios_matched = s.ios_confirmed.present && ios_digest_match;
          ios_gen = s.ios_confirmed.gen;
        };
    }
  else s

type recovery_state = {
  base_delay : int;
  dispute_delay : int;
  now : int;
  disputed : bool;
  deadline : int;
  has_first_objection : bool;
  first_objection : int;
  completed : bool;
  completed_at : int;
  has_factor : bool;
}

let recovery_init ~base_delay ~dispute_delay ~has_factor =
  {
    base_delay;
    dispute_delay;
    now = 0;
    disputed = false;
    deadline = base_delay;
    has_first_objection = false;
    first_objection = 0;
    completed = false;
    completed_at = 0;
    has_factor;
  }

let recovery_tick r = { r with now = r.now + 1 }

let recovery_object r =
  let first_objection =
    if not r.has_first_objection then r.now else r.first_objection
  in
  let extended = r.now + r.dispute_delay in
  let deadline =
    if not r.disputed then
      if extended > r.base_delay then extended else r.base_delay
    else r.deadline
  in
  { r with disputed = true; deadline; has_first_objection = true; first_objection }

let recovery_complete r =
  if (not r.completed) && r.now >= r.deadline && ((not r.disputed) || r.has_factor)
  then { r with completed = true; completed_at = r.now }
  else r
