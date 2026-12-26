import { Injectable } from '@angular/core';
import { WalletService } from '../wallet/wallet.service';
import { OperationService } from '../operation/operation.service';
import { Account } from '../wallet/wallet';
import { CONSTANTS } from '../../../environments/environment';
import { BehaviorSubject } from 'rxjs';

@Injectable()
export class DelegateService {
  public readonly bb = 'https://api.baking-bad.org/v3';
  public delegates = new BehaviorSubject<any>([]);
  private delegatesLoaded = false;
  private delegatesFetch: Promise<void> | null = null;
  private readonly delegateReadTimeoutMs = 10000;
  private delegateCache = new Map<string, any>();
  private delegateReads = new Map<string, Promise<any>>();

  constructor(private walletService: WalletService, private operationService: OperationService) {}
  getDelegate(account: Account) {
    this.operationService.getDelegate(account.address).subscribe(
      (data: any) => {
        if (data.success) {
          this.handleDelegateResponse(account, data.payload.delegate);
        }
      },
      (err) => console.log(JSON.stringify(err))
    );
  }
  handleDelegateResponse(account: Account, data: any) {
    if (data) {
      if (account.delegate !== data) {
        account.delegate = data;
        this.walletService.storeWallet();
      } else {
        //console.debug('delegate for ' + account.address + ' up to date');
      }
    } else {
      if (account.delegate !== '') {
        account.delegate = '';
        this.walletService.storeWallet();
      }
    }
  }
  getDelegates(force = false): void {
    if (CONSTANTS.TEZOS_X) {
      // Delegation and staking are not supported on Tezos X
      return;
    }
    if (CONSTANTS.MAINNET) {
      if (!force && (this.delegatesFetch || this.delegatesLoaded)) {
        return;
      }
      const request = fetch(`${this.bb}/bakers`)
        .then((response) => {
          if (!response.ok) {
            throw new Error(`Baking Bad responded with ${response.status}`);
          }
          return response.json();
        })
        .then((d) => {
          if (!Array.isArray(d) || !d.length) {
            throw new Error('Malformed Baking Bad delegates response');
          }
          this.delegatesLoaded = true;
          this.delegates.next(d);
        })
        .catch((e) => console.warn('Failed to load delegates', e))
        .finally(() => {
          if (this.delegatesFetch === request) {
            this.delegatesFetch = null;
          }
        });
      this.delegatesFetch = request;
    } else if (CONSTANTS.NETWORK === 'shadownet') {
      this.delegates.next([
        {
          address: 'tz1LHvQWc46rtzVvpKq5QdTcLdzAH1o6YCmU',
          name: 'Baking Benjamins',
          status: 'active',
          balance: 2656351,
          features: [
            {
              title: 'Contribution',
              content: {
                project: 'BakeBuddy',
                link: 'https://www.bakebuddy.xyz/'
              }
            }
          ],
          delegation: {
            enabled: true,
            minBalance: 0.01,
            fee: 0.2,
            capacity: 22460967,
            freeSpace: 21871634,
            estimatedApy: 0.0448,
            features: [
              {
                title: 'Distributed rewards',
                content: "Baker doesn't pay denunciation and revelation rewards"
              }
            ]
          },
          staking: {
            enabled: true,
            minBalance: 0,
            fee: 0.1,
            capacity: 22460967,
            freeSpace: 21834186,
            estimatedApy: 0.1512,
            features: []
          }
        }
      ]);
    }
  }

  resolveDelegateByAddress(address: string): Promise<any> {
    if (!address) {
      return Promise.resolve(null);
    }
    if (CONSTANTS.TEZOS_X) {
      return Promise.resolve(null);
    }
    if (!CONSTANTS.MAINNET) {
      if (CONSTANTS.NETWORK === 'shadownet' && !this.delegates.value?.length) {
        this.getDelegates();
      }
      return Promise.resolve(this.delegates.value?.find((d) => d?.address === address) ?? null);
    }
    const listed = this.delegates.value?.find((d) => d?.address === address);
    if (listed) {
      return Promise.resolve(listed);
    }
    if (this.delegateCache.has(address)) {
      return Promise.resolve(this.delegateCache.get(address));
    }
    let read = this.delegateReads.get(address);
    if (!read) {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), this.delegateReadTimeoutMs);
      const request = fetch(`${this.bb}/bakers/${encodeURIComponent(address)}`, { signal: controller.signal })
        .then((response) => {
          if (!response.ok) {
            throw new Error(`Baking Bad responded with ${response.status}`);
          }
          return response.json();
        })
        .then((d) => {
          const delegate = d?.address === address ? d : null;
          this.delegateCache.set(address, delegate);
          return delegate;
        })
        .catch((e) => {
          console.warn('Failed to resolve delegate', e);
          return null;
        });
      read = request.finally(() => {
        clearTimeout(timeout);
        this.delegateReads.delete(address);
      });
      this.delegateReads.set(address, read);
    }
    return read;
  }

  getLogoURL(address: string): string {
    return `https://services.tzkt.io/v1/logos/${address}.png`;
  }
}
