(* Pure authorization and recovery state machines for P3-07 (DEC-015 / DEC-023).
   Gospel specifications mirror SigningApproval.tla (OBL1, OBL4, OBL5, OBL7,
   OBL12A, OBL15A, OBL15B, OBL17) and Recovery.tla (REC6BTime, REC6COnce, REC6CFactor).

   STATUS: Source-prepared, Unrun.
   OCaml 5.5.2 conflicts with released Gospel 0.3.1 (<= 5.3.0) and Cameleer is absent
   from opam-repository ee6d1bde (see docs/program/capabilities/toolchains.md).
   This interface has NOT been typechecked by ocamlc or proved by Cameleer/Why3 yet. *)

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

(*@ predicate obl1_authorized_release (s : signing_state) =
      not s.released.present
      \/ (s.approved.present && not s.released.web_was_revoked && s.released.gen = s.approved.gen)

    predicate obl4_no_replay_or_confusion (s : signing_state) =
      s.release_count <= 1

    predicate obl5_revocation_cutoff (s : signing_state) =
      not s.released.present
      \/ (not s.released.web_was_revoked
          && s.released.gen = s.approved.gen
          && (not s.requires_ios \/ not s.released.ios_was_revoked))

    predicate obl7_approval_binding (s : signing_state) =
      not s.released.present
      \/ (s.released.chain = s.approved.chain
          && s.released.payload = s.approved.display_payload)

    predicate obl12a_no_post_revoke_approval (s : signing_state) =
      not s.approved_after_revoke

    predicate obl15a_displayed_digest_binding (s : signing_state) =
      not s.released.present
      \/ (s.released.chain = s.approved.chain
          && s.released.payload = s.approved.payload
          && s.released.payload = s.approved.display_payload
          && s.released.sim_block = s.approved.sim_block
          && s.released.epoch = s.approved.epoch
          && s.released.gen = s.approved.gen
          && s.released.at_time >= s.approved.reviewed_at
          && s.released.at_time < s.approved.expires_at
          && s.released.at_time >= s.req_sim_time
          && s.released.at_time - s.req_sim_time <= s.sim_max_age)

    predicate obl15b_ios_confirmation (s : signing_state) =
      (not s.released.present \/ not s.requires_ios)
      \/ (s.ios_confirmed.present
          && s.released.ios_matched
          && s.released.ios_gen = s.released.gen
          && not s.released.ios_was_revoked)

    predicate obl17_gen_monotonic (s : signing_state) =
      s.gen >= s.prev_gen

    predicate signing_safety_inv (s : signing_state) =
      (s.released.present <-> s.release_count = 1)
      && (s.approved.present -> s.approved.payload = s.approved.display_payload)
      && (s.ios_confirmed.present -> s.ios_confirmed.gen = s.ios_confirmed.digest.gen)
      && s.now >= s.req_sim_time
      && obl1_authorized_release s
      && obl4_no_replay_or_confusion s
      && obl5_revocation_cutoff s
      && obl7_approval_binding s
      && obl12a_no_post_revoke_approval s
      && obl15a_displayed_digest_binding s
      && obl15b_ios_confirmation s
      && obl17_gen_monotonic s *)

val signing_init :
  approval_lifetime:int ->
  sim_max_age:int ->
  req_chain:int ->
  req_payload:int ->
  req_sim_block:int ->
  requires_ios:bool ->
  signing_state
(*@ s = signing_init ~approval_lifetime ~sim_max_age ~req_chain ~req_payload ~req_sim_block ~requires_ios
    requires approval_lifetime > 0 && sim_max_age >= 0
    ensures signing_safety_inv s *)

val signing_tick : signing_state -> signing_state
(*@ next = signing_tick s
    requires signing_safety_inv s && not s.released.present
    ensures signing_safety_inv next *)

val signing_approve : signing_state -> signing_state
(*@ next = signing_approve s
    requires signing_safety_inv s
             && not s.released.present
             && not s.web_revoked
             && (not s.approved.present \/ s.approved.payload <> s.req_payload)
             && s.now - s.req_sim_time <= s.sim_max_age
    ensures signing_safety_inv next *)

val signing_ios_confirm : signing_state -> signing_state
(*@ next = signing_ios_confirm s
    requires signing_safety_inv s
             && not s.released.present
             && s.approved.present
             && not s.ios_confirmed.present
             && not s.ios_revoked
             && s.approved.gen = s.gen
    ensures signing_safety_inv next *)

val signing_release : signing_state -> signing_state
(*@ next = signing_release s
    requires signing_safety_inv s
    ensures signing_safety_inv next *)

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

(*@ predicate rec6b_time (r : recovery_state) =
      not r.completed
      \/ (r.completed_at >= r.base_delay
          && (not r.has_first_objection
              \/ r.completed_at >= r.first_objection + r.dispute_delay))

    predicate rec6c_once (r : recovery_state) =
      if not r.has_first_objection then
        not r.disputed && r.deadline = r.base_delay
      else
        r.disputed
        && r.deadline >= r.base_delay
        && r.deadline >= r.first_objection + r.dispute_delay
        && (r.deadline = r.base_delay \/ r.deadline = r.first_objection + r.dispute_delay)

    predicate rec6c_factor (r : recovery_state) =
      not r.completed \/ not r.has_first_objection \/ r.has_factor

    predicate recovery_safety_inv (r : recovery_state) =
      rec6b_time r && rec6c_once r && rec6c_factor r *)

val recovery_init :
  base_delay:int -> dispute_delay:int -> has_factor:bool -> recovery_state
(*@ r = recovery_init ~base_delay ~dispute_delay ~has_factor
    requires base_delay >= 0 && dispute_delay >= 0
    ensures recovery_safety_inv r *)

val recovery_tick : recovery_state -> recovery_state
(*@ next = recovery_tick r
    requires recovery_safety_inv r && not r.completed
    ensures recovery_safety_inv next *)

val recovery_object : recovery_state -> recovery_state
(*@ next = recovery_object r
    requires recovery_safety_inv r && not r.completed
    ensures recovery_safety_inv next *)

val recovery_complete : recovery_state -> recovery_state
(*@ next = recovery_complete r
    requires recovery_safety_inv r
    ensures recovery_safety_inv next *)
