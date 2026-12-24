import { ChangeDetectorRef, Component, ElementRef, OnDestroy, OnInit, ViewChild } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { NavigationStart, Router } from '@angular/router';
import { filter } from 'rxjs/operators';
import { DialogInvocation, InvokedDialog } from '../../invoked-dialog';
import { ModalComponent } from '../../modal.component';
import { TokenBalancesService } from '../../../../services/token-balances/token-balances.service';
import { Subscription } from 'rxjs';
import { SubjectService } from '../../../../services/subject/subject.service';
import { CONSTANTS } from '../../../../../environments/environment';
import { UnlockableService } from '../../../../services/unlockable/unlockable.service';
import { ObjktService } from '../../../../services/indexer/objkt/objkt.service';
import { TokenService } from '../../../../services/token/token.service';
import Big from 'big.js';

@Component({
  selector: 'app-token-detail',
  templateUrl: './token-detail.component.html',
  styleUrls: ['../../../../../scss/components/modals/modal.scss', '../../../../../scss/components/modals/invoked-dialog.scss']
})
export class TokenDetail extends ModalComponent implements OnInit, OnDestroy {
  @ViewChild('dialog', { static: true }) private dialog: ElementRef<HTMLDialogElement>;
  @ViewChild('content', { static: true }) private content: ElementRef<HTMLElement>;
  private invokedDialog?: InvokedDialog;
  Object = Object;
  CONSTANTS = CONSTANTS;
  token = null;
  previousInvoker?: HTMLElement;
  tokenFiltered: any = {};
  activeAccount = null;
  moreInfo = false;
  attrInfo = false;
  imageExpanded = false;
  autoOverflow = false;
  descOverflow = false;
  isNFT = false;
  assetLoaded = false;
  isAudio = false;
  name = 'token-detail';
  readonly blacklistMeta = [
    'name',
    'kind',
    'artifactAsset',
    'displayAsset',
    'thumbnailAsset',
    'rawUrl',
    'isTransferable',
    'isBooleanAmount',
    'balance',
    'category',
    'symbol',
    'decimals',
    'status',
    'shouldPreferSymbol',
    'price',
    'formats',
    'isUnknownToken'
  ];

  theme = '';

  private subscriptions: Subscription = new Subscription();
  constructor(
    private subjectService: SubjectService,
    private tokenBalancesService: TokenBalancesService,
    private tokenService: TokenService,
    private unlockableService: UnlockableService,
    private objktService: ObjktService,
    private router: Router,
    private changeDetector: ChangeDetectorRef
  ) {
    super(changeDetector);
    this.router.events
      .pipe(
        filter((event) => event instanceof NavigationStart),
        takeUntilDestroyed()
      )
      .subscribe(() => {
        if (this.isOpen) this.closeModal(false, false);
      });
  }

  override ngOnInit(): void {
    this.invokedDialog = new InvokedDialog(this.dialog.nativeElement, this.content.nativeElement);
    this.subscriptions.add(
      this.subjectService.activeAccount.subscribe((activeAccount) => {
        this.activeAccount = activeAccount;
      })
    );
    for (let type of Object.keys(CONSTANTS.FEATURE_CONTRACTS)) {
      for (let feat of Object.keys(CONSTANTS.FEATURE_CONTRACTS[type])) {
        if (document.documentElement.classList.contains(feat)) {
          this.theme = feat;
        }
        return;
      }
    }
  }

  override ngOnDestroy(): void {
    this.closeModal(false, false);
    this.subscriptions.unsubscribe();
    this.previousInvoker = undefined;
    super.ngOnDestroy();
  }

  override async open(data: {
    token: typeof this.token;
    invoker?: HTMLElement;
    fallbackFocus?: (HTMLElement | undefined)[];
    invocation?: DialogInvocation;
  }): Promise<void> {
    this.reset();
    this.token = data.token;
    this.previousInvoker = data.invocation?.invoker ?? data.invoker;
    if (this.token) {
      Object.keys(this.token)
        .filter((key) => !this.blacklistMeta.includes(key))
        .forEach((key) => (this.tokenFiltered[key] = this.token[key]));
    }
    this.isNFT = this.tokenBalancesService.isNFT(this.token);
    this.descOverflow = this.token?.description && this.token?.description.length > 250 ? true : false;
    if (this.token) {
      this.objktService.resolveToken(this.token.contractAddress, this.token.id).then((d) => {
        if (Object.keys(this.tokenFiltered).length === 0) {
          return;
        }
        this.token.floorPrice = d?.floor_price ? Big(d.floor_price).div(1000000) : undefined;
        d?.last_sale ? (d.last_sale = Big(d.last_sale).div(1000000)) : undefined;
        this.tokenFiltered = { ...d, ...this.tokenFiltered };
        this.tokenFiltered.attributes = this.tokenFiltered?.attributes?.sort((a, b) =>
          a.attribute.name > b.attribute.name ? 1 : a.attribute.name < b.attribute.name ? -1 : 0
        );
        const size = d?.editions;
        this.tokenFiltered.attributes = this.tokenFiltered?.attributes
          ? this.tokenFiltered.attributes?.map((attr) => {
              if (attr.attribute?.attribute_counts?.length) {
                attr.attribute.freq = (attr.attribute?.attribute_counts[0].editions * 100) / size;
                attr.attribute.freq = attr.attribute.freq === 0 ? undefined : attr.attribute.freq > 100 ? '—' : attr.attribute.freq.toFixed(2) + '%';
              }
              return attr;
            })
          : [];
      });
    }
    const fallbackTargets = [...(data.fallbackFocus ?? []), ...this.findLogicalSuccessors(data.invoker)].filter((el): el is HTMLElement => Boolean(el));
    const invocation: DialogInvocation | undefined =
      data.invocation ?? (data.invoker ? { invoker: data.invoker, focusAfterClose: [data.invoker, ...fallbackTargets] } : undefined);
    this.isOpen = true;
    this.changeDetector.detectChanges();
    this.invokedDialog?.open(invocation);
  }

  private findLogicalSuccessors(invoker?: HTMLElement): HTMLElement[] {
    if (!invoker) return [];
    const row = invoker.closest('app-balance-token, app-nfts-token');
    const section = invoker.closest('app-balances, app-nfts, .main-container, main, section') ?? invoker.ownerDocument.body;
    const interactive = Array.from(section.querySelectorAll<HTMLElement>('button:not(:disabled), a[href], [tabindex]:not([tabindex="-1"])')).filter(
      (el) => el !== invoker && (!row || !row.contains(el)) && !el.closest('dialog')
    );
    const headings = Array.from(section.querySelectorAll<HTMLElement>('[data-send-fallback], h1[tabindex="-1"], h2[tabindex="-1"]')).filter(
      (el) => el !== invoker && (!row || !row.contains(el)) && !el.closest('dialog')
    );
    const pageFallback = invoker.ownerDocument.querySelector<HTMLElement>('[data-send-fallback]');
    return Array.from(new Set([...interactive, ...headings, ...(pageFallback ? [pageFallback] : [])]));
  }

  override close(animate = false, restoreFocus = false): void {
    this.invokedDialog?.close({ animate, restoreFocus });
    this.isOpen = false;
    this.previousInvoker = undefined;
    this.reset();
  }

  closeModal(animate = true, restoreFocus = true): void {
    if (!this.isOpen && animate) return;
    this.close(animate, restoreFocus);
    if (ModalComponent.currentModel.value.name === this.name) {
      ModalComponent.currentModel.next({ name: '', data: null });
    }
  }

  expand(): void {
    this.moreInfo = !this.moreInfo;
    if (!this.autoOverflow) {
      setTimeout(() => {
        this.autoOverflow = !this.autoOverflow;
      }, 160);
    } else {
      this.autoOverflow = !this.autoOverflow;
    }
  }

  expandImage(): void {
    this.imageExpanded = !this.imageExpanded;
  }

  async toggleFeature(type, feat): Promise<void> {
    this.theme = this.unlockableService.toggleFeature(type, feat) ? feat : '';
  }

  reset(): void {
    this.moreInfo = false;
    this.attrInfo = false;
    this.imageExpanded = false;
    this.descOverflow = false;
    this.assetLoaded = false;
    this.isAudio = false;
    this.tokenFiltered = {};
  }
}
