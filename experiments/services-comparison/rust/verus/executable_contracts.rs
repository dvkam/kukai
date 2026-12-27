// Contracts for rust/src/state_machine.rs. check.py attaches them to every constructor and transition of that file
// and verifies the result together with the obligation predicates from state_machine_proof.rs.
// Each `*_spec` is Init or the matching action of SigningApproval.tla or Recovery.tla: the guard, then the exact next state.

pub open spec fn approval_digest(s: SigningState) -> ApprovalDigest {
    ApprovalDigest {
        present: true,
        chain: s.req_chain,
        payload: s.req_payload,
        display_payload: s.req_payload,
        sim_block: s.req_sim_block,
        epoch: s.epoch,
        gen: s.gen,
        reviewed_at: s.now,
        expires_at: (s.now + s.approval_lifetime) as u64,
        requires_ios: s.requires_ios,
    }
}

impl SigningState {
    pub open spec fn inv(self) -> bool {
        signing_safety_inv(self)
    }

    pub open spec fn new_spec(
        approval_lifetime: u64,
        sim_max_age: u64,
        req_chain: u64,
        req_payload: u64,
        req_sim_block: u64,
        requires_ios: bool,
        next: Self,
    ) -> bool {
        next == (Self {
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
            approved: no_approval(),
            ios_confirmed: no_ios(),
            release_count: 0,
            released: no_release(),
        })
    }

    pub open spec fn pending(self) -> bool {
        !self.released.present && self.approved.present
    }

    pub open spec fn tick_spec(self, next: Self) -> bool {
        !self.released.present && self.now < u64::MAX && next == (Self { now: (self.now + 1) as u64, ..self })
    }

    pub open spec fn approve_spec(self, next: Self) -> bool {
        &&& !self.released.present
        &&& !self.web_revoked
        &&& !self.approved.present || self.approved.payload != self.req_payload
        &&& self.now - self.req_sim_time <= self.sim_max_age
        &&& self.now + self.approval_lifetime <= u64::MAX
        &&& next == (Self { approved: approval_digest(self), ..self })
    }

    pub open spec fn ios_confirm_spec(self, next: Self) -> bool {
        &&& self.pending()
        &&& !self.ios_confirmed.present
        &&& !self.ios_revoked
        &&& self.approved.gen == self.gen
        &&& next == (Self {
            ios_confirmed: IosConfirmation { present: true, digest: self.approved, gen: self.gen },
            ..self
        })
    }

    pub open spec fn mutate_chain_spec(self, new_chain: u64, next: Self) -> bool {
        self.pending() && next == (Self { req_chain: new_chain, ..self })
    }

    pub open spec fn mutate_payload_spec(self, new_payload: u64, next: Self) -> bool {
        self.pending() && next == (Self { req_payload: new_payload, ..self })
    }

    pub open spec fn drift_sim_block_spec(self, new_sim_block: u64, next: Self) -> bool {
        self.pending() && next == (Self { req_sim_block: new_sim_block, ..self })
    }

    pub open spec fn switch_epoch_spec(self, next: Self) -> bool {
        self.pending() && self.epoch < u64::MAX && next == (Self { epoch: (self.epoch + 1) as u64, ..self })
    }

    pub open spec fn revoke_web_spec(self, next: Self) -> bool {
        !self.released.present && next == (Self { web_revoked: true, ..self })
    }

    pub open spec fn revoke_ios_spec(self, next: Self) -> bool {
        !self.released.present && next == (Self { ios_revoked: true, ..self })
    }

    pub open spec fn bump_gen_spec(self, next: Self) -> bool {
        &&& self.pending()
        &&& self.gen < u64::MAX
        &&& next == (Self { prev_gen: self.gen, gen: (self.gen + 1) as u64, ..self })
    }

    pub open spec fn release_spec(self, next: Self) -> bool {
        let ios_matched = self.ios_confirmed.present && self.ios_confirmed.digest == self.approved;
        &&& self.approved.present
        &&& self.release_count == 0
        &&& !self.web_revoked
        &&& self.gen == self.approved.gen
        &&& self.epoch == self.approved.epoch
        &&& self.req_chain == self.approved.chain
        &&& self.req_payload == self.approved.payload
        &&& self.req_sim_block == self.approved.sim_block
        &&& self.approved.reviewed_at <= self.now < self.approved.expires_at
        &&& self.now - self.req_sim_time <= self.sim_max_age
        &&& self.requires_ios ==> !self.ios_revoked && ios_matched
        &&& next == (Self {
            release_count: 1,
            released: ReleaseRecord {
                present: true,
                chain: self.req_chain,
                payload: self.req_payload,
                sim_block: self.req_sim_block,
                epoch: self.epoch,
                gen: self.gen,
                at_time: self.now,
                web_was_revoked: false,
                ios_was_revoked: self.ios_revoked,
                ios_matched,
                ios_gen: self.ios_confirmed.gen,
            },
            ..self
        })
    }
}

impl RecoveryState {
    pub open spec fn inv(self) -> bool {
        // REC6BTime and REC6CFactor
        &&& self.completed_at matches Some(t) ==> {
            &&& t >= self.base_delay
            &&& self.first_objection matches Some(f) ==> t >= f + self.dispute_delay && self.has_factor
        }
        // REC6COnce
        &&& match self.first_objection {
            None => !self.disputed && self.deadline == self.base_delay,
            Some(f) => {
                &&& self.disputed
                &&& self.deadline == vstd::math::max(self.base_delay as int, f + self.dispute_delay)
            },
        }
    }

    pub open spec fn new_spec(base_delay: u64, dispute_delay: u64, has_factor: bool, next: Self) -> bool {
        next == (Self {
            base_delay,
            dispute_delay,
            now: 0,
            disputed: false,
            deadline: base_delay,
            first_objection: None,
            completed_at: None,
            has_factor,
        })
    }

    pub open spec fn tick_spec(self, next: Self) -> bool {
        self.completed_at is None && self.now < u64::MAX && next == (Self { now: (self.now + 1) as u64, ..self })
    }

    pub open spec fn object_spec(self, next: Self) -> bool {
        let extended = vstd::math::max(self.base_delay as int, self.now + self.dispute_delay);
        &&& self.completed_at is None
        &&& next == if self.disputed {
            self
        } else {
            Self { disputed: true, deadline: extended as u64, first_objection: Some(self.now), ..self }
        }
    }

    pub open spec fn complete_spec(self, next: Self) -> bool {
        &&& self.completed_at is None
        &&& self.now >= self.deadline
        &&& self.disputed ==> self.has_factor
        &&& next == (Self { completed_at: Some(self.now), ..self })
    }
}
