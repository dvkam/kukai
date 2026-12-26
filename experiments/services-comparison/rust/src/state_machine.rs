//! Pure authorization and recovery state machines for P3-07 (DEC-015 / DEC-023).
//!
//! Executable Rust counterpart to `verus/state_machine_proof.rs`, mirroring
//! `SigningApproval.tla` (OBL1, OBL4, OBL5, OBL7, OBL12A, OBL15A, OBL15B, OBL17)
//! and `Recovery.tla` (REC6BTime, REC6COnce, REC6CFactor).

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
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

impl ApprovalDigest {
  pub const NONE: Self = Self {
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
}

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub struct IosConfirmation {
  pub present: bool,
  pub digest: ApprovalDigest,
  pub gen: u64,
}

impl IosConfirmation {
  pub const NONE: Self = Self {
    present: false,
    digest: ApprovalDigest::NONE,
    gen: 0,
  };
}

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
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

impl ReleaseRecord {
  pub const NONE: Self = Self {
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
  };
}

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub enum TransitionError {
  AlreadyReleased,
  AlreadyApprovedForPayload,
  WebRevoked,
  IosRevoked,
  NoApproval,
  IosAlreadyConfirmed,
  GenerationMismatch,
  EpochMismatch,
  ChainMismatch,
  PayloadMismatch,
  SimBlockMismatch,
  ClockBeforeReview,
  ApprovalExpired,
  SimulationStale,
  IosConfirmationRequired,
  IosDigestMismatch,
  ReplayAttempt,
  Overflow,
  AlreadyCompleted,
  DeadlineNotReached,
  DisputeFactorRequired,
}

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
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

impl SigningState {
  pub fn new(
    approval_lifetime: u64,
    sim_max_age: u64,
    req_chain: u64,
    req_payload: u64,
    req_sim_block: u64,
    requires_ios: bool,
  ) -> Self {
    Self {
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
      approved: ApprovalDigest::NONE,
      ios_confirmed: IosConfirmation::NONE,
      release_count: 0,
      released: ReleaseRecord::NONE,
    }
  }

  pub fn tick(self) -> Result<Self, TransitionError> {
    if self.released.present {
      return Err(TransitionError::AlreadyReleased);
    }
    let next_now = self.now.checked_add(1).ok_or(TransitionError::Overflow)?;
    Ok(Self {
      now: next_now,
      ..self
    })
  }

  pub fn approve(self) -> Result<Self, TransitionError> {
    if self.released.present {
      return Err(TransitionError::AlreadyReleased);
    }
    if self.web_revoked {
      return Err(TransitionError::WebRevoked);
    }
    if self.approved.present && self.approved.payload == self.req_payload {
      return Err(TransitionError::AlreadyApprovedForPayload);
    }
    if self.now.saturating_sub(self.req_sim_time) > self.sim_max_age {
      return Err(TransitionError::SimulationStale);
    }
    let expires_at = self
      .now
      .checked_add(self.approval_lifetime)
      .ok_or(TransitionError::Overflow)?;
    let approved = ApprovalDigest {
      present: true,
      chain: self.req_chain,
      payload: self.req_payload,
      display_payload: self.req_payload,
      sim_block: self.req_sim_block,
      epoch: self.epoch,
      gen: self.gen,
      reviewed_at: self.now,
      expires_at,
      requires_ios: self.requires_ios,
    };
    Ok(Self {
      approved_after_revoke: self.approved_after_revoke || self.web_revoked,
      approved,
      ..self
    })
  }

  pub fn ios_confirm(self) -> Result<Self, TransitionError> {
    if self.released.present {
      return Err(TransitionError::AlreadyReleased);
    }
    if !self.approved.present {
      return Err(TransitionError::NoApproval);
    }
    if self.ios_confirmed.present {
      return Err(TransitionError::IosAlreadyConfirmed);
    }
    if self.ios_revoked {
      return Err(TransitionError::IosRevoked);
    }
    if self.approved.gen != self.gen {
      return Err(TransitionError::GenerationMismatch);
    }
    Ok(Self {
      ios_confirmed: IosConfirmation {
        present: true,
        digest: self.approved,
        gen: self.gen,
      },
      ..self
    })
  }

  pub fn mutate_chain(self, new_chain: u64) -> Result<Self, TransitionError> {
    if self.released.present {
      return Err(TransitionError::AlreadyReleased);
    }
    if !self.approved.present {
      return Err(TransitionError::NoApproval);
    }
    Ok(Self {
      req_chain: new_chain,
      ..self
    })
  }

  pub fn mutate_payload(self, new_payload: u64) -> Result<Self, TransitionError> {
    if self.released.present {
      return Err(TransitionError::AlreadyReleased);
    }
    if !self.approved.present {
      return Err(TransitionError::NoApproval);
    }
    Ok(Self {
      req_payload: new_payload,
      ..self
    })
  }

  pub fn drift_sim_block(self, new_sim_block: u64) -> Result<Self, TransitionError> {
    if self.released.present {
      return Err(TransitionError::AlreadyReleased);
    }
    if !self.approved.present {
      return Err(TransitionError::NoApproval);
    }
    Ok(Self {
      req_sim_block: new_sim_block,
      ..self
    })
  }

  pub fn switch_epoch(self) -> Result<Self, TransitionError> {
    if self.released.present {
      return Err(TransitionError::AlreadyReleased);
    }
    if !self.approved.present {
      return Err(TransitionError::NoApproval);
    }
    let next_epoch = self.epoch.checked_add(1).ok_or(TransitionError::Overflow)?;
    Ok(Self {
      epoch: next_epoch,
      ..self
    })
  }

  pub fn revoke_web(self) -> Result<Self, TransitionError> {
    if self.released.present {
      return Err(TransitionError::AlreadyReleased);
    }
    Ok(Self {
      web_revoked: true,
      ..self
    })
  }

  pub fn revoke_ios(self) -> Result<Self, TransitionError> {
    if self.released.present {
      return Err(TransitionError::AlreadyReleased);
    }
    Ok(Self {
      ios_revoked: true,
      ..self
    })
  }

  pub fn bump_gen(self) -> Result<Self, TransitionError> {
    if self.released.present {
      return Err(TransitionError::AlreadyReleased);
    }
    if !self.approved.present {
      return Err(TransitionError::NoApproval);
    }
    let next_gen = self.gen.checked_add(1).ok_or(TransitionError::Overflow)?;
    Ok(Self {
      prev_gen: self.gen,
      gen: next_gen,
      ..self
    })
  }

  pub fn release(self) -> Result<Self, TransitionError> {
    if self.release_count > 0 {
      return Err(TransitionError::ReplayAttempt);
    }
    if !self.approved.present {
      return Err(TransitionError::NoApproval);
    }
    if self.web_revoked {
      return Err(TransitionError::WebRevoked);
    }
    if self.gen != self.approved.gen {
      return Err(TransitionError::GenerationMismatch);
    }
    if self.epoch != self.approved.epoch {
      return Err(TransitionError::EpochMismatch);
    }
    if self.req_chain != self.approved.chain {
      return Err(TransitionError::ChainMismatch);
    }
    if self.req_payload != self.approved.payload {
      return Err(TransitionError::PayloadMismatch);
    }
    if self.req_sim_block != self.approved.sim_block {
      return Err(TransitionError::SimBlockMismatch);
    }
    if self.now < self.approved.reviewed_at {
      return Err(TransitionError::ClockBeforeReview);
    }
    if self.now >= self.approved.expires_at {
      return Err(TransitionError::ApprovalExpired);
    }
    if self.now.saturating_sub(self.req_sim_time) > self.sim_max_age {
      return Err(TransitionError::SimulationStale);
    }
    let ios_matched = self.ios_confirmed.present && self.ios_confirmed.digest == self.approved;
    if self.requires_ios {
      if !self.ios_confirmed.present {
        return Err(TransitionError::IosConfirmationRequired);
      }
      if self.ios_revoked {
        return Err(TransitionError::IosRevoked);
      }
      if !ios_matched {
        return Err(TransitionError::IosDigestMismatch);
      }
    }
    Ok(Self {
      release_count: self.release_count + 1,
      released: ReleaseRecord {
        present: true,
        chain: self.req_chain,
        payload: self.req_payload,
        sim_block: self.req_sim_block,
        epoch: self.epoch,
        gen: self.gen,
        at_time: self.now,
        web_was_revoked: self.web_revoked,
        ios_was_revoked: self.ios_revoked,
        ios_matched,
        ios_gen: self.ios_confirmed.gen,
      },
      ..self
    })
  }

  pub fn safety_invariants_hold(&self) -> bool {
    let obl1 = !self.released.present
      || (self.approved.present
        && !self.released.web_was_revoked
        && self.released.gen == self.approved.gen);
    let obl4 = self.release_count <= 1;
    let obl5 = !self.released.present
      || (!self.released.web_was_revoked
        && self.released.gen == self.approved.gen
        && (!self.requires_ios || !self.released.ios_was_revoked));
    let obl7 = !self.released.present
      || (self.released.chain == self.approved.chain
        && self.released.payload == self.approved.display_payload);
    let obl12a = !self.approved_after_revoke;
    let obl15a = !self.released.present
      || (self.released.chain == self.approved.chain
        && self.released.payload == self.approved.payload
        && self.released.payload == self.approved.display_payload
        && self.released.sim_block == self.approved.sim_block
        && self.released.epoch == self.approved.epoch
        && self.released.gen == self.approved.gen
        && self.released.at_time >= self.approved.reviewed_at
        && self.released.at_time < self.approved.expires_at
        && self.released.at_time >= self.req_sim_time
        && self.released.at_time - self.req_sim_time <= self.sim_max_age);
    let obl15b = (!self.released.present || !self.requires_ios)
      || (self.ios_confirmed.present
        && self.released.ios_matched
        && self.released.ios_gen == self.released.gen
        && !self.released.ios_was_revoked);
    let obl17 = self.gen >= self.prev_gen;

    obl1 && obl4 && obl5 && obl7 && obl12a && obl15a && obl15b && obl17
  }
}

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub struct RecoveryState {
  pub base_delay: u64,
  pub dispute_delay: u64,
  pub now: u64,
  pub disputed: bool,
  pub deadline: u64,
  pub first_objection: Option<u64>,
  pub completed_at: Option<u64>,
  pub has_factor: bool,
}

impl RecoveryState {
  pub fn new(base_delay: u64, dispute_delay: u64, has_factor: bool) -> Self {
    Self {
      base_delay,
      dispute_delay,
      now: 0,
      disputed: false,
      deadline: base_delay,
      first_objection: None,
      completed_at: None,
      has_factor,
    }
  }

  pub fn tick(self) -> Result<Self, TransitionError> {
    if self.completed_at.is_some() {
      return Err(TransitionError::AlreadyCompleted);
    }
    let next_now = self.now.checked_add(1).ok_or(TransitionError::Overflow)?;
    Ok(Self {
      now: next_now,
      ..self
    })
  }

  pub fn object(self) -> Result<Self, TransitionError> {
    if self.completed_at.is_some() {
      return Err(TransitionError::AlreadyCompleted);
    }
    let extended = self
      .now
      .checked_add(self.dispute_delay)
      .ok_or(TransitionError::Overflow)?;
    let next_first = match self.first_objection {
      None => Some(self.now),
      first => first,
    };
    let next_deadline = if !self.disputed {
      extended.max(self.base_delay)
    } else {
      self.deadline
    };
    Ok(Self {
      disputed: true,
      deadline: next_deadline,
      first_objection: next_first,
      ..self
    })
  }

  pub fn complete(self) -> Result<Self, TransitionError> {
    if self.completed_at.is_some() {
      return Err(TransitionError::AlreadyCompleted);
    }
    if self.now < self.deadline {
      return Err(TransitionError::DeadlineNotReached);
    }
    if self.disputed && !self.has_factor {
      return Err(TransitionError::DisputeFactorRequired);
    }
    Ok(Self {
      completed_at: Some(self.now),
      ..self
    })
  }

  pub fn safety_invariants_hold(&self) -> bool {
    let rec6b_time = match self.completed_at {
      None => true,
      Some(t) => {
        t >= self.base_delay
          && match self.first_objection {
            None => true,
            Some(obj) => t >= obj + self.dispute_delay,
          }
      }
    };
    let rec6c_once = match self.first_objection {
      None => !self.disputed && self.deadline == self.base_delay,
      Some(obj) => {
        self.disputed
          && self.deadline >= self.base_delay
          && self.deadline >= obj + self.dispute_delay
          && (self.deadline == self.base_delay || self.deadline == obj + self.dispute_delay)
      }
    };
    let rec6c_factor =
      self.completed_at.is_none() || self.first_objection.is_none() || self.has_factor;

    rec6b_time && rec6c_once && rec6c_factor
  }
}
