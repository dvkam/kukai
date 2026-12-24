--------------------------- MODULE SigningApproval ---------------------------
EXTENDS Naturals, Integers

CONSTANTS
    Horizon,          \* Bounded discrete clock horizon (e.g. 4)
    ApprovalLifetime, \* Bounded approval expiry window (e.g. 2)
    SimMaxAge,        \* Bounded simulation freshness window (e.g. 2)
    MaxEpoch,         \* Bounded account/network selection epoch (e.g. 2)
    MaxGen            \* Bounded device generation counter (e.g. 2)

VARIABLES
    now,
    epoch,
    gen,
    prevGen,
    webRevoked,
    iosRevoked,
    approvedAfterRevoke,
    reqChain,
    reqPayload,
    reqSimBlock,
    reqSimTime,
    requiresIos,
    approved,
    iosConfirmed,
    releaseCount,
    released

vars == <<now, epoch, gen, prevGen, webRevoked, iosRevoked, approvedAfterRevoke,
          reqChain, reqPayload, reqSimBlock, reqSimTime, requiresIos,
          approved, iosConfirmed, releaseCount, released>>

Digest(pres, ch, pay, disp, blk, ep, gn, revAt, expAt, reqIos) ==
    [present |-> pres, chain |-> ch, payload |-> pay, displayPayload |-> disp,
     simBlock |-> blk, epoch |-> ep, gen |-> gn, reviewedAt |-> revAt,
     expiresAt |-> expAt, requiresIos |-> reqIos]

NoApproval == Digest(FALSE, 0, 0, 0, 0, 0, 0, 0, 0, FALSE)
NoIos == [present |-> FALSE, digest |-> NoApproval, gen |-> 0]
NoRelease ==
    [present |-> FALSE, chain |-> 0, payload |-> 0, simBlock |-> 0,
     epoch |-> 0, gen |-> 0, atTime |-> 0, webWasRevoked |-> FALSE,
     iosWasRevoked |-> FALSE, iosMatched |-> FALSE, iosGen |-> 0]

Init ==
    /\ now = 0
    /\ epoch = 1
    /\ gen = 1
    /\ prevGen = 1
    /\ webRevoked = FALSE
    /\ iosRevoked = FALSE
    /\ approvedAfterRevoke = FALSE
    /\ reqChain = 1
    /\ reqPayload = 1
    /\ reqSimBlock = 1
    /\ reqSimTime = 0
    /\ requiresIos \in BOOLEAN
    /\ approved = NoApproval
    /\ iosConfirmed = NoIos
    /\ releaseCount = 0
    /\ released = NoRelease

Tick ==
    /\ ~released.present
    /\ now < Horizon
    /\ now' = now + 1
    /\ UNCHANGED <<epoch, gen, prevGen, webRevoked, iosRevoked, approvedAfterRevoke,
                   reqChain, reqPayload, reqSimBlock, reqSimTime, requiresIos,
                   approved, iosConfirmed, releaseCount, released>>

Approve ==
    /\ ~released.present
    /\ ~webRevoked
    /\ (~approved.present \/ approved.payload # reqPayload)
    /\ now - reqSimTime <= SimMaxAge
    /\ approvedAfterRevoke' = (approvedAfterRevoke \/ webRevoked)
    /\ approved' = Digest(TRUE, reqChain, reqPayload, reqPayload, reqSimBlock,
                          epoch, gen, now, now + ApprovalLifetime, requiresIos)
    /\ UNCHANGED <<now, epoch, gen, prevGen, webRevoked, iosRevoked,
                   reqChain, reqPayload, reqSimBlock, reqSimTime, requiresIos,
                   iosConfirmed, releaseCount, released>>

IosConfirm ==
    /\ ~released.present
    /\ approved.present
    /\ ~iosConfirmed.present
    /\ ~iosRevoked
    /\ approved.gen = gen
    /\ iosConfirmed' = [present |-> TRUE, digest |-> approved, gen |-> gen]
    /\ UNCHANGED <<now, epoch, gen, prevGen, webRevoked, iosRevoked, approvedAfterRevoke,
                   reqChain, reqPayload, reqSimBlock, reqSimTime, requiresIos,
                   approved, releaseCount, released>>

MutateChain ==
    /\ ~released.present
    /\ approved.present
    /\ reqChain = 1
    /\ reqChain' = 2
    /\ UNCHANGED <<now, epoch, gen, prevGen, webRevoked, iosRevoked, approvedAfterRevoke,
                   reqPayload, reqSimBlock, reqSimTime, requiresIos,
                   approved, iosConfirmed, releaseCount, released>>

MutatePayload ==
    /\ ~released.present
    /\ approved.present
    /\ reqPayload = 1
    /\ reqPayload' = 2
    /\ UNCHANGED <<now, epoch, gen, prevGen, webRevoked, iosRevoked, approvedAfterRevoke,
                   reqChain, reqSimBlock, reqSimTime, requiresIos,
                   approved, iosConfirmed, releaseCount, released>>

DriftSimBlock ==
    /\ ~released.present
    /\ approved.present
    /\ reqSimBlock = 1
    /\ reqSimBlock' = 2
    /\ UNCHANGED <<now, epoch, gen, prevGen, webRevoked, iosRevoked, approvedAfterRevoke,
                   reqChain, reqPayload, reqSimTime, requiresIos,
                   approved, iosConfirmed, releaseCount, released>>

SwitchEpoch ==
    /\ ~released.present
    /\ approved.present
    /\ epoch < MaxEpoch
    /\ epoch' = epoch + 1
    /\ UNCHANGED <<now, gen, prevGen, webRevoked, iosRevoked, approvedAfterRevoke,
                   reqChain, reqPayload, reqSimBlock, reqSimTime, requiresIos,
                   approved, iosConfirmed, releaseCount, released>>

RevokeWeb ==
    /\ ~released.present
    /\ ~webRevoked
    /\ webRevoked' = TRUE
    /\ UNCHANGED <<now, epoch, gen, prevGen, iosRevoked, approvedAfterRevoke,
                   reqChain, reqPayload, reqSimBlock, reqSimTime, requiresIos,
                   approved, iosConfirmed, releaseCount, released>>

RevokeIos ==
    /\ ~released.present
    /\ ~iosRevoked
    /\ iosRevoked' = TRUE
    /\ UNCHANGED <<now, epoch, gen, prevGen, webRevoked, approvedAfterRevoke,
                   reqChain, reqPayload, reqSimBlock, reqSimTime, requiresIos,
                   approved, iosConfirmed, releaseCount, released>>

BumpGen ==
    /\ ~released.present
    /\ approved.present
    /\ gen < MaxGen
    /\ prevGen' = gen
    /\ gen' = gen + 1
    /\ UNCHANGED <<now, epoch, webRevoked, iosRevoked, approvedAfterRevoke,
                   reqChain, reqPayload, reqSimBlock, reqSimTime, requiresIos,
                   approved, iosConfirmed, releaseCount, released>>

Release ==
    /\ approved.present
    /\ releaseCount = 0
    /\ ~webRevoked
    /\ gen = approved.gen
    /\ epoch = approved.epoch
    /\ reqChain = approved.chain
    /\ reqPayload = approved.payload
    /\ reqSimBlock = approved.simBlock
    /\ now >= approved.reviewedAt
    /\ now < approved.expiresAt
    /\ now - reqSimTime <= SimMaxAge
    /\ (~requiresIos \/ (iosConfirmed.present /\ ~iosRevoked /\ iosConfirmed.digest = approved))
    /\ releaseCount' = releaseCount + 1
    /\ released' = [
           present |-> TRUE,
           chain |-> reqChain,
           payload |-> reqPayload,
           simBlock |-> reqSimBlock,
           epoch |-> epoch,
           gen |-> gen,
           atTime |-> now,
           webWasRevoked |-> webRevoked,
           iosWasRevoked |-> iosRevoked,
           iosMatched |-> (iosConfirmed.present /\ iosConfirmed.digest = approved),
           iosGen |-> iosConfirmed.gen
       ]
    /\ UNCHANGED <<now, epoch, gen, prevGen, webRevoked, iosRevoked, approvedAfterRevoke,
                   reqChain, reqPayload, reqSimBlock, reqSimTime, requiresIos,
                   approved, iosConfirmed>>

Next ==
    \/ Tick
    \/ Approve
    \/ IosConfirm
    \/ MutateChain
    \/ MutatePayload
    \/ DriftSimBlock
    \/ SwitchEpoch
    \/ RevokeWeb
    \/ RevokeIos
    \/ BumpGen
    \/ Release
    \/ ((released.present \/ now = Horizon) /\ UNCHANGED vars)

Spec == Init /\ [][Next]_vars

TypeOK ==
    /\ now \in 0..Horizon
    /\ epoch \in 1..MaxEpoch
    /\ gen \in 1..MaxGen
    /\ prevGen \in 1..MaxGen
    /\ webRevoked \in BOOLEAN
    /\ iosRevoked \in BOOLEAN
    /\ approvedAfterRevoke \in BOOLEAN
    /\ reqChain \in {1, 2}
    /\ reqPayload \in {1, 2}
    /\ reqSimBlock \in {1, 2}
    /\ reqSimTime \in 0..Horizon
    /\ requiresIos \in BOOLEAN
    /\ releaseCount \in 0..2
    /\ approved.present \in BOOLEAN
    /\ iosConfirmed.present \in BOOLEAN
    /\ released.present \in BOOLEAN

OBL1_AuthorizedRelease ==
    ~released.present \/
    (approved.present /\ ~released.webWasRevoked /\ released.gen = approved.gen)

OBL4_NoReplayOrConfusion ==
    releaseCount <= 1

OBL5_RevocationCutoff ==
    ~released.present \/
    (~released.webWasRevoked /\ released.gen = approved.gen /\ (~requiresIos \/ ~released.iosWasRevoked))

OBL7_ApprovalBinding ==
    ~released.present \/
    (released.chain = approved.chain /\ released.payload = approved.displayPayload)

OBL12A_NoPostRevokeApproval ==
    ~approvedAfterRevoke

OBL15A_DisplayedDigestBinding ==
    ~released.present \/
    ( /\ released.chain = approved.chain
      /\ released.payload = approved.payload
      /\ released.payload = approved.displayPayload
      /\ released.simBlock = approved.simBlock
      /\ released.epoch = approved.epoch
      /\ released.gen = approved.gen
      /\ released.atTime >= approved.reviewedAt
      /\ released.atTime < approved.expiresAt
      /\ released.atTime - reqSimTime <= SimMaxAge )

OBL15B_IosConfirmation ==
    (~released.present \/ ~requiresIos) \/
    (iosConfirmed.present /\ released.iosMatched /\ released.iosGen = released.gen /\ ~released.iosWasRevoked)

OBL17_GenMonotonic ==
    gen >= prevGen

\* Witness predicates: TLC refutes these to prove both release paths are reachable.
NoOrdinaryRelease == ~(released.present /\ ~requiresIos)
NoIosGatedRelease == ~(released.present /\ requiresIos /\ iosConfirmed.present)
=============================================================================
