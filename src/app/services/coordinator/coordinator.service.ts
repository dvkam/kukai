import { Injectable } from '@angular/core';
import { ActivityService } from '../activity/activity.service';
import { TzrateService } from '../tzrate/tzrate.service';
import { BalanceService } from '../balance/balance.service';
import { WalletService } from '../wallet/wallet.service';
import { DelegateService } from '../delegate/delegate.service';
import { OperationService } from '../operation/operation.service';
import { Account, OpStatus, TorusWallet } from '../wallet/wallet';
import Big from 'big.js';
import { TokenService } from '../token/token.service';
import { LookupService } from '../lookup/lookup.service';
import { CONSTANTS } from '../../../environments/environment';
import { SubjectService } from '../subject/subject.service';
import { interval, Subscription } from 'rxjs';
import { SignalService } from '../indexer/signal/signal.service';
import { UnlockableService } from '../unlockable/unlockable.service';
import { DipDupService } from '../indexer/dipdup/dipdup.service';
import { KukaiService } from '../kukai/kukai.service';
import { Router } from '@angular/router';
import { Location } from '@angular/common';

export interface ScheduleData {
  pkh: string;
  state: State;
  interval: any;
  stateCounter: number;
  baseDelay: number;
  lastUpdate?: number;
  update?: Subscription;
}
enum State {
  UpToDate,
  Wait,
  Updating
}

@Injectable()
export class CoordinatorService {
  scheduler = new Map<string, ScheduleData>();
  defaultDelayActivity = CONSTANTS.MAINNET ? 30000 : 15000; // 30/15s
  shortDelayActivity = 5000; // 5s
  longDelayActivity = 120000; // 2m
  defaultDelayPrice = 300000; // 5m
  tzrateInterval: any;
  accounts: Account[];
  private readonly dipdupTokenContracts = new Set<string>();
  private dipdupPriceRefreshInFlight = false;
  private dipdupPriceRefreshQueued = false;
  private dipdupPriceRefreshQueuedForce = false;
  private dipdupPriceRefreshForced = false;
  private dipdupPriceRefreshContracts = new Set<string>();
  private dipdupPriceRefreshGeneration = 0;
  private readonly dipdupRetryDelay = 60000; // 1m
  private dipdupRetryAt = 0;
  constructor(
    private activityService: ActivityService,
    private tzrateService: TzrateService,
    private walletService: WalletService,
    private balanceService: BalanceService,
    private delegateService: DelegateService,
    private operationService: OperationService,
    private tokenService: TokenService,
    private dipdupService: DipDupService,
    private lookupService: LookupService,
    private subjectService: SubjectService,
    private signalService: SignalService,
    private unlockableService: UnlockableService,
    private kukaiService: KukaiService,
    public router: Router,
    private location: Location
  ) {
    this.subjectService.logout.subscribe((o) => {
      if (!!o) {
        this.stopAll();
      }
    });
    this.subjectService.activeAccount.subscribe((activeAccount) => {
      if (this.walletService.wallet) {
        this.accounts = this.walletService.wallet.getAccounts();
        this.accounts.forEach(({ address }) => {
          if (address === activeAccount?.address) {
            this.start(activeAccount.address, this.defaultDelayActivity);
          } else {
            this.start(address, this.longDelayActivity);
          }
        });
        this.startXTZ();
      }
    });
  }
  startXTZ() {
    if (!this.tzrateInterval) {
      // console.debug('Start scheduler XTZ');
      this.signalService.init();
      const update = () => {
        this.tzrateService.getTzrate();
        this.refreshDipDupPrices(true);
        this.lookupService.recheckWalletAddresses(true);
        this.kukaiService.fetchExploreData();
        this.kukaiService.fetchDiscoverItems();
      };
      this.tzrateInterval = interval(this.defaultDelayPrice).subscribe(() => update());
      update();
    }
  }
  async start(pkh: string, delay: number) {
    this.unlockableService.restoreFeatures();
    if (pkh && !this.scheduler.get(pkh)) {
      this.accounts = this.walletService.wallet.getAccounts();
      // console.debug('Start scheduler ' + this.scheduler.size + ' ' + pkh);
      const scheduleData: ScheduleData = {
        pkh: pkh,
        state: State.UpToDate,
        interval: interval(delay).subscribe(() => this.update(pkh)),
        stateCounter: 0,
        baseDelay: delay
      };
      this.scheduler.set(pkh, scheduleData);
      this.update(pkh);
    } else if (pkh && this.scheduler.get(pkh)) {
      this.setBaseDelay(pkh, delay);
    }
  }
  async boost(pkh: string, metadata: any = null) {
    const path = this.location.path();
    const embedded = path.startsWith('/embedded');
    if (embedded) {
      return;
    }
    // Expect action
    console.log('boost ' + pkh);
    if (this.walletService.addressExists(pkh)) {
      if (metadata) {
        this.addUnconfirmedOperations(pkh, metadata);
      }
      if (!this.scheduler.get(pkh)) {
        await this.start(pkh, this.defaultDelayActivity);
      }
      this.signalService.subscribeToAccount(pkh);
      if (this.scheduler.get(pkh).state !== State.Wait) {
        this.changeState(pkh, State.Wait);
        this.update(pkh);
        const counter = this.scheduler.get(pkh).stateCounter;
        setTimeout(() => {
          // Failsafe
          if (this.scheduler?.size && this.scheduler.get(pkh)?.stateCounter === counter) {
            console.log('Timeout from wait state');
            this.changeState(pkh, State.UpToDate);
          }
        }, 60000);
      }
    }
  }
  async update(pkh) {
    const schedule = this.scheduler.get(pkh);
    if (!schedule || schedule.update) {
      return;
    }
    schedule.lastUpdate = Date.now();
    const update = this.activityService.updateTransactions(pkh).subscribe(
      (ans) => {
        switch (schedule.state) {
          case State.UpToDate: {
            if (!ans.upToDate) {
              this.changeState(pkh, State.Updating);
            }
            break;
          }
          case State.Wait: {
            if (!ans.upToDate) {
              this.changeState(pkh, State.Updating);
            } else {
              this.setDelay(pkh, this.shortDelayActivity);
            }
            break;
          }
          case State.Updating: {
            if (ans.upToDate) {
              this.changeState(pkh, State.UpToDate);
            } else {
              this.setDelay(pkh, this.shortDelayActivity);
            }
            break;
          }
          default: {
            console.log('No state found!');
            break;
          }
        }
        const acc = this.walletService.wallet?.getAccount(pkh);
        if (acc && !isNaN(ans.balance)) {
          this.updateAccountState(acc, ans);
        }
        this.refreshDipDupPrices();
        if (acc?.activities?.length) {
          const latestActivity = acc.activities[0];
          if (latestActivity.status === OpStatus.UNCONFIRMED) {
            const age = new Date().getTime() - new Date(latestActivity.timestamp).getTime();
            if (age > 3600000) {
              // 60m
              acc.activities.shift();
              this.walletService.storeWallet();
            }
          }
        }
        if (this.walletService.wallet instanceof TorusWallet) {
          this.walletService.wallet.checkSkExpiration();
        }
      },
      (err) => {
        console.log('Error in update()');
        console.error(err);
        const scheduleData: ScheduleData = this.scheduler.get(pkh);
        if (scheduleData) {
          this.setDelay(pkh, scheduleData.baseDelay ?? this.defaultDelayActivity);
        }
      }
    );
    schedule.update = update;
    update.add(() => (schedule.update = undefined));
  }
  private isDipDupEnabled(): boolean {
    return CONSTANTS.MAINNET;
  }
  private getHeldTokenContracts(): Set<string> {
    const tokenContracts = new Set<string>();
    for (const account of this.walletService.wallet?.getAccounts() ?? []) {
      for (const token of account.getTokenBalances()) {
        const contract = token.tokenId?.split(':')[0];
        if (contract) {
          tokenContracts.add(contract);
        }
      }
    }
    return tokenContracts;
  }
  private refreshDipDupPrices(force = false) {
    if (!this.isDipDupEnabled()) {
      return;
    }
    const tokenContracts = this.getHeldTokenContracts();
    if (!tokenContracts.size) {
      this.dipdupPriceRefreshGeneration++;
      this.dipdupPriceRefreshInFlight = false;
      this.dipdupPriceRefreshQueued = false;
      this.dipdupPriceRefreshQueuedForce = false;
      this.dipdupPriceRefreshForced = false;
      this.dipdupPriceRefreshContracts.clear();
      this.dipdupTokenContracts.clear();
      return;
    }
    for (const contract of [...this.dipdupTokenContracts]) {
      if (!tokenContracts.has(contract)) {
        this.dipdupTokenContracts.delete(contract);
      }
    }
    const newContracts = [...tokenContracts].filter((contract) => !this.dipdupTokenContracts.has(contract));
    if (!force && (!newContracts.length || Date.now() < this.dipdupRetryAt)) {
      return;
    }
    if (this.dipdupPriceRefreshInFlight) {
      const forceCovered = this.dipdupPriceRefreshForced && [...tokenContracts].every((contract) => this.dipdupPriceRefreshContracts.has(contract));
      const discoveryNeeded = [...tokenContracts].some(
        (contract) => !this.dipdupTokenContracts.has(contract) && !this.dipdupPriceRefreshContracts.has(contract)
      );
      if (force && !forceCovered) {
        this.dipdupPriceRefreshQueued = true;
        this.dipdupPriceRefreshQueuedForce = true;
      } else if (discoveryNeeded) {
        this.dipdupPriceRefreshQueued = true;
      }
      return;
    }
    this.dipdupPriceRefreshInFlight = true;
    this.dipdupPriceRefreshForced = force;
    const contracts = force ? [...tokenContracts] : newContracts;
    this.dipdupPriceRefreshContracts = new Set(contracts);
    const generation = this.dipdupPriceRefreshGeneration;
    const finish = (success: boolean, error?: unknown) => {
      if (generation !== this.dipdupPriceRefreshGeneration) {
        return;
      }
      if (error) {
        console.error(error);
      }
      this.dipdupPriceRefreshInFlight = false;
      this.dipdupPriceRefreshForced = false;
      this.dipdupPriceRefreshContracts.clear();
      // Every account poll ends up here, so without a pause an outage would be retried on each of them.
      this.dipdupRetryAt = success ? 0 : Date.now() + this.dipdupRetryDelay;
      if (success) {
        const currentContracts = this.getHeldTokenContracts();
        for (const contract of contracts) {
          if (currentContracts.has(contract)) {
            this.dipdupTokenContracts.add(contract);
          }
        }
      }
      if (this.dipdupPriceRefreshQueued) {
        const queuedForce = this.dipdupPriceRefreshQueuedForce;
        this.dipdupPriceRefreshQueued = false;
        this.dipdupPriceRefreshQueuedForce = false;
        this.refreshDipDupPrices(queuedForce);
      }
    };
    this.dipdupService.fetchTokensMidPrice(contracts).then(
      () => finish(true),
      (error) => finish(false, error)
    );
  }

  updateAccountState(acc: Account, payload: any) {
    this.balanceService.updateAccountBalance(acc, payload);
    this.delegateService.handleDelegateResponse(acc, payload.delegate);
  }
  changeState(pkh: string, newState: State) {
    const scheduleData: ScheduleData = this.scheduler.get(pkh);
    scheduleData.state = newState;
    if (newState === State.Wait || newState === State.Updating) {
      this.setDelay(pkh, this.shortDelayActivity);
    } else if (newState === State.UpToDate) {
      this.setDelay(pkh, scheduleData.baseDelay ?? this.defaultDelayActivity);
    }
    scheduleData.stateCounter++;
    this.scheduler.set(pkh, scheduleData);
  }
  setBaseDelay(pkh: string, time: number) {
    const scheduleData: ScheduleData = this.scheduler.get(pkh);
    if (!scheduleData || scheduleData.baseDelay === time) {
      return;
    }
    scheduleData.baseDelay = time;
    if (scheduleData.state === State.UpToDate) {
      this.setDelay(pkh, time);
      // An account that was polled slowly can be older than its new cadence allows.
      if (Date.now() - (scheduleData.lastUpdate ?? 0) >= time) {
        this.update(pkh);
      }
    } else {
      this.scheduler.set(pkh, scheduleData);
    }
  }
  setDelay(pkh: string, time: number) {
    const scheduleData: ScheduleData = this.scheduler.get(pkh);
    if (scheduleData.interval) {
      scheduleData.interval.unsubscribe();
    }
    scheduleData.interval = interval(time).subscribe(() => this.update(pkh));
    this.scheduler.set(pkh, scheduleData);
  }
  stopAll() {
    if (this.walletService.wallet) {
      if (this.accounts?.length) {
        console.log('Stop all schedulers');
        for (const account of this.accounts) {
          this.stop(account.address);
        }
      }
      if (this.tzrateInterval) {
        this.tzrateInterval.unsubscribe();
        this.tzrateInterval = null;
      }
    }
    this.dipdupPriceRefreshGeneration++;
    this.dipdupPriceRefreshInFlight = false;
    this.dipdupPriceRefreshQueued = false;
    this.dipdupPriceRefreshQueuedForce = false;
    this.dipdupPriceRefreshForced = false;
    this.dipdupPriceRefreshContracts.clear();
    this.dipdupTokenContracts.clear();
    this.dipdupRetryAt = 0;
  }
  async stop(pkh) {
    console.log('Stop scheduler ' + this.accounts.findIndex((a) => a.address === pkh));
    const schedule = this.scheduler.get(pkh);
    if (schedule) {
      schedule.interval.unsubscribe();
      schedule.update?.unsubscribe();
      this.scheduler.delete(pkh);
    }
  }
  addUnconfirmedOperations(from: string, metadata: any) {
    const account = this.walletService.wallet?.getAccount(from);
    if (!account.activities) {
      return;
    }
    if (metadata.operations) {
      let ktCounter = 0;
      for (const op of metadata.operations) {
        switch (op?.kind) {
          case 'transaction':
            const transaction = {
              type: 'transaction',
              status: OpStatus.UNCONFIRMED,
              amount: op.amount,
              fee: null,
              source: { address: from },
              destination: { address: op.destination },
              hash: metadata.opHash,
              block: null,
              timestamp: new Date().getTime(),
              entrypoint: op.parameters?.entrypoint ? op.parameters.entrypoint : ''
            };
            account.activities.unshift(transaction);
            break;
          case 'delegation':
            const delegation = {
              type: 'delegation',
              status: OpStatus.UNCONFIRMED,
              amount: null,
              fee: null,
              source: { address: from },
              destination: { address: metadata.delegate },
              hash: metadata.opHash,
              block: null,
              timestamp: new Date().getTime()
            };
            account?.activities.unshift(delegation);
            break;
          case 'origination':
            const origination = {
              type: 'origination',
              status: OpStatus.UNCONFIRMED,
              amount: op.balance,
              fee: null,
              source: { address: from },
              destination: { address: metadata?.kt1[ktCounter++] },
              hash: metadata.opHash,
              block: null,
              timestamp: new Date().getTime()
            };
            account?.activities.unshift(origination);
            break;
          default:
        }
      }
    } else if (metadata.transactions) {
      console.log('Unconfirmed transactions:');
      console.log(metadata.transactions);
      const decimals =
        metadata.tokenTransfer && this.tokenService.getAsset(metadata.tokenTransfer) ? this.tokenService.getAsset(metadata.tokenTransfer).decimals : 6;
      for (const op of metadata.transactions) {
        const transaction = {
          type: 'transaction',
          status: OpStatus.UNCONFIRMED,
          amount: Big(op.amount)
            .times(10 ** decimals)
            .toString(),
          fee: null,
          source: { address: from },
          destination: { address: op.destination },
          hash: metadata.opHash,
          block: null,
          timestamp: new Date().getTime(),
          tokenId: metadata.tokenTransfer ? metadata.tokenTransfer : undefined,
          entrypoint: op.parameters?.entrypoint ? op.parameters.entrypoint : ''
        };
        if (['stake', 'unstake', 'finalize_unstake'].includes(transaction.entrypoint) && op.destination === from) {
          transaction.type = 'staking';
          transaction.destination = { address: account.delegate };
        }
        account.activities.unshift(transaction);
        const destinationAccount = this.walletService.wallet?.getAccount(op.destination);
        if (destinationAccount && transaction.type === 'transaction') {
          destinationAccount.activities.unshift({ ...transaction });
        }
      }
    } else if (metadata.delegate !== undefined) {
      const delegation = {
        type: 'delegation',
        status: OpStatus.UNCONFIRMED,
        amount: null,
        fee: null,
        source: { address: from },
        destination: { address: metadata.delegate },
        hash: metadata.opHash,
        block: null,
        timestamp: new Date().getTime()
      };
      account?.activities.unshift(delegation);
    } else if (metadata.origination !== undefined) {
      const origination = {
        type: 'origination',
        status: OpStatus.UNCONFIRMED,
        amount: metadata.origination.balance,
        fee: null,
        source: { address: from },
        destination: { address: metadata.kt1 },
        hash: metadata.opHash,
        block: null,
        timestamp: new Date().getTime()
      };
      account?.activities.unshift(origination);
    } else {
      console.log('Unknown metadata', metadata);
    }
    this.walletService.storeWallet();
  }
}
