// Unbounded Verus formal safety proof of the P3-07 pure authorization & recovery state machine.
// Mirrors SigningApproval.tla (OBL1, OBL4, OBL5, OBL7, OBL12A, OBL15A, OBL15B, OBL17)
// and Recovery.tla (REC6BTime, REC6COnce, REC6CFactor) over unbounded u64 domains.

use vstd::prelude::*;

verus! {

#[derive(PartialEq, Eq, Clone, Copy)]
pub struct ApprovalDigest {
    pub present: bool,
    pub chain: u64,
    pub payload: u64,
    pub display_payload: u64,
    pub sim_block: u64,
    pub epoch: u64,
    pub gen: u64,
    pub reviewed_at: u64,
    pub expires_at: u64,
    pub requires_ios: bool,
}

#[derive(PartialEq, Eq, Clone, Copy)]
pub struct IosConfirmation {
    pub present: bool,
    pub digest: ApprovalDigest,
    pub gen: u64,
}

#[derive(PartialEq, Eq, Clone, Copy)]
pub struct ReleaseRecord {
    pub present: bool,
    pub chain: u64,
    pub payload: u64,
    pub sim_block: u64,
    pub epoch: u64,
    pub gen: u64,
    pub at_time: u64,
    pub web_was_revoked: bool,
    pub ios_was_revoked: bool,
    pub ios_matched: bool,
    pub ios_gen: u64,
}

#[derive(PartialEq, Eq, Clone, Copy)]
pub struct SigningState {
    pub approval_lifetime: u64,
    pub sim_max_age: u64,
    pub now: u64,
    pub epoch: u64,
    pub gen: u64,
    pub prev_gen: u64,
    pub web_revoked: bool,
    pub ios_revoked: bool,
    pub approved_after_revoke: bool,
    pub req_chain: u64,
    pub req_payload: u64,
    pub req_sim_block: u64,
    pub req_sim_time: u64,
    pub requires_ios: bool,
    pub approved: ApprovalDigest,
    pub ios_confirmed: IosConfirmation,
    pub release_count: u64,
    pub released: ReleaseRecord,
}

pub open spec fn no_approval() -> ApprovalDigest {
    ApprovalDigest {
        present: false,
        chain: 0,
        payload: 0,
        display_payload: 0,
        sim_block: 0,
        epoch: 0,
        gen: 0,
        reviewed_at: 0,
        expires_at: 0,
        requires_ios: false,
    }
}

pub open spec fn no_ios() -> IosConfirmation {
    IosConfirmation {
        present: false,
        digest: no_approval(),
        gen: 0,
    }
}

pub open spec fn no_release() -> ReleaseRecord {
    ReleaseRecord {
        present: false,
        chain: 0,
        payload: 0,
        sim_block: 0,
        epoch: 0,
        gen: 0,
        at_time: 0,
        web_was_revoked: false,
        ios_was_revoked: false,
        ios_matched: false,
        ios_gen: 0,
    }
}

pub open spec fn obl1_authorized_release(s: SigningState) -> bool {
    !s.released.present
        || (s.approved.present && !s.released.web_was_revoked && s.released.gen == s.approved.gen)
}

pub open spec fn obl4_no_replay_or_confusion(s: SigningState) -> bool {
    s.release_count <= 1
}

pub open spec fn obl5_revocation_cutoff(s: SigningState) -> bool {
    !s.released.present
        || (!s.released.web_was_revoked
            && s.released.gen == s.approved.gen
            && (!s.requires_ios || !s.released.ios_was_revoked))
}

pub open spec fn obl7_approval_binding(s: SigningState) -> bool {
    !s.released.present
        || (s.released.chain == s.approved.chain
            && s.released.payload == s.approved.display_payload)
}

pub open spec fn obl12a_no_post_revoke_approval(s: SigningState) -> bool {
    !s.approved_after_revoke
}

pub open spec fn obl15a_displayed_digest_binding(s: SigningState) -> bool {
    !s.released.present
        || (s.released.chain == s.approved.chain
            && s.released.payload == s.approved.payload
            && s.released.payload == s.approved.display_payload
            && s.released.sim_block == s.approved.sim_block
            && s.released.epoch == s.approved.epoch
            && s.released.gen == s.approved.gen
            && s.released.at_time >= s.approved.reviewed_at
            && s.released.at_time < s.approved.expires_at
            && s.released.at_time >= s.req_sim_time
            && s.released.at_time - s.req_sim_time <= s.sim_max_age)
}

pub open spec fn obl15b_ios_confirmation(s: SigningState) -> bool {
    (!s.released.present || !s.requires_ios)
        || (s.ios_confirmed.present
            && s.released.ios_matched
            && s.released.ios_gen == s.released.gen
            && !s.released.ios_was_revoked)
}

pub open spec fn obl17_gen_monotonic(s: SigningState) -> bool {
    s.gen >= s.prev_gen
}

pub open spec fn signing_safety_inv(s: SigningState) -> bool {
    // Structural inductive clauses
    (s.released.present == (s.release_count == 1))
        && (s.approved.present ==> s.approved.payload == s.approved.display_payload)
        && (s.ios_confirmed.present ==> s.ios_confirmed.gen == s.ios_confirmed.digest.gen)
        && (s.now >= s.req_sim_time)
        // Eight frozen safety obligations from SigningApproval.tla
        && obl1_authorized_release(s)
        && obl4_no_replay_or_confusion(s)
        && obl5_revocation_cutoff(s)
        && obl7_approval_binding(s)
        && obl12a_no_post_revoke_approval(s)
        && obl15a_displayed_digest_binding(s)
        && obl15b_ios_confirmation(s)
        && obl17_gen_monotonic(s)
}

pub fn signing_init(
    approval_lifetime: u64,
    sim_max_age: u64,
    req_chain: u64,
    req_payload: u64,
    req_sim_block: u64,
    requires_ios: bool,
) -> (s: SigningState)
    requires
        approval_lifetime > 0,
    ensures
        signing_safety_inv(s),
        s.approval_lifetime == approval_lifetime,
        s.sim_max_age == sim_max_age,
        s.now == 0,
        s.epoch == 1,
        s.gen == 1,
        s.prev_gen == 1,
        !s.web_revoked,
        !s.ios_revoked,
        !s.approved_after_revoke,
        s.req_chain == req_chain,
        s.req_payload == req_payload,
        s.req_sim_block == req_sim_block,
        s.req_sim_time == 0,
        s.requires_ios == requires_ios,
        !s.approved.present,
        !s.ios_confirmed.present,
        s.release_count == 0,
        !s.released.present,
{
    let empty_digest = ApprovalDigest {
        present: false,
        chain: 0,
        payload: 0,
        display_payload: 0,
        sim_block: 0,
        epoch: 0,
        gen: 0,
        reviewed_at: 0,
        expires_at: 0,
        requires_ios: false,
    };
    SigningState {
        approval_lifetime,
        sim_max_age,
        now: 0,
        epoch: 1,
        gen: 1,
        prev_gen: 1,
        web_revoked: false,
        ios_revoked: false,
        approved_after_revoke: false,
        req_chain,
        req_payload,
        req_sim_block,
        req_sim_time: 0,
        requires_ios,
        approved: empty_digest,
        ios_confirmed: IosConfirmation {
            present: false,
            digest: empty_digest,
            gen: 0,
        },
        release_count: 0,
        released: ReleaseRecord {
            present: false,
            chain: 0,
            payload: 0,
            sim_block: 0,
            epoch: 0,
            gen: 0,
            at_time: 0,
            web_was_revoked: false,
            ios_was_revoked: false,
            ios_matched: false,
            ios_gen: 0,
        },
    }
}

pub fn signing_tick(s: SigningState) -> (next: SigningState)
    requires
        signing_safety_inv(s),
        !s.released.present,
        s.now < u64::MAX,
    ensures
        signing_safety_inv(next),
{
    SigningState {
        now: s.now + 1,
        ..s
    }
}

pub fn signing_approve(s: SigningState) -> (next: SigningState)
    requires
        signing_safety_inv(s),
        !s.released.present,
        !s.web_revoked,
        !s.approved.present || s.approved.payload != s.req_payload,
        s.now - s.req_sim_time <= s.sim_max_age,
        s.now <= u64::MAX - s.approval_lifetime,
    ensures
        signing_safety_inv(next),
        next.approved.present,
        next.approved.chain == s.req_chain,
        next.approved.payload == s.req_payload,
        next.approved.display_payload == s.req_payload,
        next.approved.sim_block == s.req_sim_block,
        next.approved.epoch == s.epoch,
        next.approved.gen == s.gen,
        next.approved.reviewed_at == s.now,
        next.approved.expires_at == s.now + s.approval_lifetime,
        next.approved.requires_ios == s.requires_ios,
        next.now == s.now,
        next.epoch == s.epoch,
        next.gen == s.gen,
        next.web_revoked == s.web_revoked,
        next.ios_revoked == s.ios_revoked,
        next.req_chain == s.req_chain,
        next.req_payload == s.req_payload,
        next.req_sim_block == s.req_sim_block,
        next.req_sim_time == s.req_sim_time,
        next.sim_max_age == s.sim_max_age,
        next.requires_ios == s.requires_ios,
        next.ios_confirmed == s.ios_confirmed,
        next.release_count == s.release_count,
        next.released == s.released,
{
    let new_approved = ApprovalDigest {
        present: true,
        chain: s.req_chain,
        payload: s.req_payload,
        display_payload: s.req_payload,
        sim_block: s.req_sim_block,
        epoch: s.epoch,
        gen: s.gen,
        reviewed_at: s.now,
        expires_at: s.now + s.approval_lifetime,
        requires_ios: s.requires_ios,
    };
    SigningState {
        approved_after_revoke: s.approved_after_revoke || s.web_revoked,
        approved: new_approved,
        ..s
    }
}

pub fn signing_ios_confirm(s: SigningState) -> (next: SigningState)
    requires
        signing_safety_inv(s),
        !s.released.present,
        s.approved.present,
        !s.ios_confirmed.present,
        !s.ios_revoked,
        s.approved.gen == s.gen,
    ensures
        signing_safety_inv(next),
        next.ios_confirmed.present,
        next.ios_confirmed.digest == s.approved,
        next.ios_confirmed.gen == s.gen,
        next.approved == s.approved,
        next.now == s.now,
        next.epoch == s.epoch,
        next.gen == s.gen,
        next.web_revoked == s.web_revoked,
        next.ios_revoked == s.ios_revoked,
        next.req_chain == s.req_chain,
        next.req_payload == s.req_payload,
        next.req_sim_block == s.req_sim_block,
        next.req_sim_time == s.req_sim_time,
        next.sim_max_age == s.sim_max_age,
        next.requires_ios == s.requires_ios,
        next.release_count == s.release_count,
        next.released == s.released,
{
    SigningState {
        ios_confirmed: IosConfirmation {
            present: true,
            digest: s.approved,
            gen: s.gen,
        },
        ..s
    }
}

pub fn signing_mutate_chain(s: SigningState, new_chain: u64) -> (next: SigningState)
    requires
        signing_safety_inv(s),
        !s.released.present,
        s.approved.present,
    ensures
        signing_safety_inv(next),
{
    SigningState {
        req_chain: new_chain,
        ..s
    }
}

pub fn signing_mutate_payload(s: SigningState, new_payload: u64) -> (next: SigningState)
    requires
        signing_safety_inv(s),
        !s.released.present,
        s.approved.present,
    ensures
        signing_safety_inv(next),
{
    SigningState {
        req_payload: new_payload,
        ..s
    }
}

pub fn signing_drift_sim_block(s: SigningState, new_sim_block: u64) -> (next: SigningState)
    requires
        signing_safety_inv(s),
        !s.released.present,
        s.approved.present,
    ensures
        signing_safety_inv(next),
{
    SigningState {
        req_sim_block: new_sim_block,
        ..s
    }
}

pub fn signing_switch_epoch(s: SigningState) -> (next: SigningState)
    requires
        signing_safety_inv(s),
        !s.released.present,
        s.approved.present,
        s.epoch < u64::MAX,
    ensures
        signing_safety_inv(next),
{
    SigningState {
        epoch: s.epoch + 1,
        ..s
    }
}

pub fn signing_revoke_web(s: SigningState) -> (next: SigningState)
    requires
        signing_safety_inv(s),
        !s.released.present,
    ensures
        signing_safety_inv(next),
{
    SigningState {
        web_revoked: true,
        ..s
    }
}

pub fn signing_revoke_ios(s: SigningState) -> (next: SigningState)
    requires
        signing_safety_inv(s),
        !s.released.present,
    ensures
        signing_safety_inv(next),
{
    SigningState {
        ios_revoked: true,
        ..s
    }
}

pub fn signing_bump_gen(s: SigningState) -> (next: SigningState)
    requires
        signing_safety_inv(s),
        !s.released.present,
        s.approved.present,
        s.gen < u64::MAX,
    ensures
        signing_safety_inv(next),
{
    SigningState {
        prev_gen: s.gen,
        gen: s.gen + 1,
        ..s
    }
}

pub fn signing_release(s: SigningState) -> (next: SigningState)
    requires
        signing_safety_inv(s),
    ensures
        signing_safety_inv(next),
        next.requires_ios == s.requires_ios,
        next.ios_confirmed == s.ios_confirmed,
        (s.approved.present
            && s.release_count == 0
            && !s.web_revoked
            && s.gen == s.approved.gen
            && s.epoch == s.approved.epoch
            && s.req_chain == s.approved.chain
            && s.req_payload == s.approved.payload
            && s.req_sim_block == s.approved.sim_block
            && s.now >= s.approved.reviewed_at
            && s.now < s.approved.expires_at
            && s.now - s.req_sim_time <= s.sim_max_age
            && (!s.requires_ios
                || (s.ios_confirmed.present
                    && !s.ios_revoked
                    && s.ios_confirmed.digest == s.approved)))
            ==> next.released.present,
{
    // Guarded release transition: if any mandatory safety condition fails, refuse without mutating state.
    let ios_digest_match =
        s.ios_confirmed.digest.present == s.approved.present
            && s.ios_confirmed.digest.chain == s.approved.chain
            && s.ios_confirmed.digest.payload == s.approved.payload
            && s.ios_confirmed.digest.display_payload == s.approved.display_payload
            && s.ios_confirmed.digest.sim_block == s.approved.sim_block
            && s.ios_confirmed.digest.epoch == s.approved.epoch
            && s.ios_confirmed.digest.gen == s.approved.gen
            && s.ios_confirmed.digest.reviewed_at == s.approved.reviewed_at
            && s.ios_confirmed.digest.expires_at == s.approved.expires_at
            && s.ios_confirmed.digest.requires_ios == s.approved.requires_ios;

    let guard_approved = s.approved.present;
    let guard_single_use = s.release_count == 0;
    let guard_web_active = !s.web_revoked;
    let guard_gen = s.gen == s.approved.gen;
    let guard_epoch = s.epoch == s.approved.epoch;
    let guard_chain = s.req_chain == s.approved.chain;
    let guard_payload = s.req_payload == s.approved.payload;
    let guard_sim_block = s.req_sim_block == s.approved.sim_block;
    let guard_reviewed_at = s.now >= s.approved.reviewed_at;
    let guard_not_expired = s.now < s.approved.expires_at;
    let guard_sim_fresh = s.now - s.req_sim_time <= s.sim_max_age;
    let guard_ios = !s.requires_ios
        || (s.ios_confirmed.present && !s.ios_revoked && ios_digest_match);

    if guard_approved
        && guard_single_use
        && guard_web_active
        && guard_gen
        && guard_epoch
        && guard_chain
        && guard_payload
        && guard_sim_block
        && guard_reviewed_at
        && guard_not_expired
        && guard_sim_fresh
        && guard_ios
    {
        SigningState {
            release_count: s.release_count + 1,
            released: ReleaseRecord {
                present: true,
                chain: s.req_chain,
                payload: s.req_payload,
                sim_block: s.req_sim_block,
                epoch: s.epoch,
                gen: s.gen,
                at_time: s.now,
                web_was_revoked: s.web_revoked,
                ios_was_revoked: s.ios_revoked,
                ios_matched: s.ios_confirmed.present && ios_digest_match,
                ios_gen: s.ios_confirmed.gen,
            },
            ..s
        }
    } else {
        s
    }
}

// Reachability witnesses for SigningState (prove guards are not vacuously unreachable).
pub fn witness_ordinary_release() -> (s: SigningState)
    ensures
        signing_safety_inv(s),
        s.released.present,
        !s.requires_ios,
{
    let s0 = signing_init(2, 2, 1, 1, 1, false);
    let s1 = signing_approve(s0);
    signing_release(s1)
}

pub fn witness_ios_gated_release() -> (s: SigningState)
    ensures
        signing_safety_inv(s),
        s.released.present,
        s.requires_ios,
        s.ios_confirmed.present,
{
    let s0 = signing_init(2, 2, 1, 1, 1, true);
    let s1 = signing_approve(s0);
    let s2 = signing_ios_confirm(s1);
    signing_release(s2)
}

// ---------------------------------------------------------------------------
// Recovery timing & dispute state machine (Recovery.tla: REC6BTime, REC6COnce, REC6CFactor)
// ---------------------------------------------------------------------------

#[derive(PartialEq, Eq, Clone, Copy)]
pub struct RecoveryState {
    pub base_delay: u64,
    pub dispute_delay: u64,
    pub now: u64,
    pub disputed: bool,
    pub deadline: u64,
    pub has_first_objection: bool,
    pub first_objection: u64,
    pub completed: bool,
    pub completed_at: u64,
    pub has_factor: bool,
}

pub open spec fn rec6b_time(r: RecoveryState) -> bool {
    !r.completed
        || (r.completed_at >= r.base_delay
            && (!r.has_first_objection
                || r.completed_at >= r.first_objection + r.dispute_delay))
}

pub open spec fn rec6c_once(r: RecoveryState) -> bool {
    if !r.has_first_objection {
        !r.disputed && r.deadline == r.base_delay
    } else {
        r.disputed
            && r.deadline >= r.base_delay
            && r.deadline >= r.first_objection + r.dispute_delay
            && (r.deadline == r.base_delay || r.deadline == r.first_objection + r.dispute_delay)
    }
}

pub open spec fn rec6c_factor(r: RecoveryState) -> bool {
    !r.completed || !r.has_first_objection || r.has_factor
}

pub open spec fn recovery_safety_inv(r: RecoveryState) -> bool {
    rec6b_time(r) && rec6c_once(r) && rec6c_factor(r)
}

pub fn recovery_init(base_delay: u64, dispute_delay: u64, has_factor: bool) -> (r: RecoveryState)
    ensures
        recovery_safety_inv(r),
        r.base_delay == base_delay,
        r.dispute_delay == dispute_delay,
        r.now == 0,
        !r.disputed,
        r.deadline == base_delay,
        !r.has_first_objection,
        !r.completed,
        r.has_factor == has_factor,
{
    RecoveryState {
        base_delay,
        dispute_delay,
        now: 0,
        disputed: false,
        deadline: base_delay,
        has_first_objection: false,
        first_objection: 0,
        completed: false,
        completed_at: 0,
        has_factor,
    }
}

pub fn recovery_tick(r: RecoveryState) -> (next: RecoveryState)
    requires
        recovery_safety_inv(r),
        !r.completed,
        r.now < u64::MAX,
    ensures
        recovery_safety_inv(next),
        next.now == r.now + 1,
        next.base_delay == r.base_delay,
        next.dispute_delay == r.dispute_delay,
        next.disputed == r.disputed,
        next.deadline == r.deadline,
        next.has_first_objection == r.has_first_objection,
        next.first_objection == r.first_objection,
        next.completed == r.completed,
        next.has_factor == r.has_factor,
{
    RecoveryState {
        now: r.now + 1,
        ..r
    }
}

pub fn recovery_object(r: RecoveryState) -> (next: RecoveryState)
    requires
        recovery_safety_inv(r),
        !r.completed,
        r.now <= u64::MAX - r.dispute_delay,
    ensures
        recovery_safety_inv(next),
        next.now == r.now,
        next.base_delay == r.base_delay,
        next.dispute_delay == r.dispute_delay,
        next.disputed,
        next.has_first_objection,
        next.completed == r.completed,
        next.has_factor == r.has_factor,
        next.deadline as int == if !r.disputed {
            if r.now + r.dispute_delay > r.base_delay {
                r.now + r.dispute_delay
            } else {
                r.base_delay as int
            }
        } else {
            r.deadline as int
        },
{
    let next_has_first = true;
    let next_first = if !r.has_first_objection { r.now } else { r.first_objection };
    let extended = r.now + r.dispute_delay;
    let next_deadline = if !r.disputed {
        if extended > r.base_delay { extended } else { r.base_delay }
    } else {
        r.deadline
    };
    RecoveryState {
        disputed: true,
        deadline: next_deadline,
        has_first_objection: next_has_first,
        first_objection: next_first,
        ..r
    }
}

pub fn recovery_complete(r: RecoveryState) -> (next: RecoveryState)
    requires
        recovery_safety_inv(r),
    ensures
        recovery_safety_inv(next),
        next.has_first_objection == r.has_first_objection,
        next.has_factor == r.has_factor,
        (!r.completed && r.now >= r.deadline && (!r.disputed || r.has_factor))
            ==> next.completed,
{
    let guard_pending = !r.completed;
    let guard_deadline = r.now >= r.deadline;
    let guard_factor = !r.disputed || r.has_factor;
    if guard_pending && guard_deadline && guard_factor {
        RecoveryState {
            completed: true,
            completed_at: r.now,
            ..r
        }
    } else {
        r
    }
}

// Reachability witnesses for RecoveryState.
pub fn witness_ordinary_recovery() -> (r: RecoveryState)
    ensures
        recovery_safety_inv(r),
        r.completed,
        !r.has_first_objection,
        !r.has_factor,
{
    let r0 = recovery_init(2, 3, false);
    let r1 = recovery_tick(r0);
    let r2 = recovery_tick(r1);
    recovery_complete(r2)
}

pub fn witness_disputed_recovery() -> (r: RecoveryState)
    ensures
        recovery_safety_inv(r),
        r.completed,
        r.has_first_objection,
        r.has_factor,
{
    let r0 = recovery_init(2, 3, true);
    let r1 = recovery_tick(r0);
    let r2 = recovery_object(r1);
    let r3 = recovery_tick(r2);
    let r4 = recovery_tick(r3);
    let r5 = recovery_tick(r4);
    recovery_complete(r5)
}

fn main() {}

} // verus!
