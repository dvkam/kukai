import { CommonModule } from '@angular/common';
import { NO_ERRORS_SCHEMA } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';
import { BehaviorSubject, Subject } from 'rxjs';
import { TokenDetail } from './token-detail.component';
import { ModalComponent } from '../../modal.component';
import { WalletDialogDirective } from '../../wallet-dialog.directive';
import { SubjectService } from '../../../../services/subject/subject.service';
import { TokenBalancesService } from '../../../../services/token-balances/token-balances.service';
import { TokenService } from '../../../../services/token/token.service';
import { UnlockableService } from '../../../../services/unlockable/unlockable.service';
import { ObjktService } from '../../../../services/indexer/objkt/objkt.service';

describe('TokenDetail', () => {
  let invoker: HTMLDivElement;

  beforeEach(async () => {
    ModalComponent.currentModel.next({ name: '', data: null });
    invoker = document.createElement('div');
    invoker.setAttribute('role', 'button');
    invoker.tabIndex = 0;
    invoker.textContent = 'Sample NFT';
    document.body.appendChild(invoker);

    await TestBed.configureTestingModule({
      imports: [CommonModule, WalletDialogDirective],
      declarations: [TokenDetail],
      schemas: [NO_ERRORS_SCHEMA],
      providers: [
        { provide: SubjectService, useValue: { activeAccount: new BehaviorSubject(null) } },
        { provide: TokenBalancesService, useValue: { isNFT: () => true } },
        { provide: TokenService, useValue: {} },
        { provide: UnlockableService, useValue: { toggleFeature: () => false } },
        { provide: ObjktService, useValue: { resolveToken: () => Promise.resolve(null) } },
        { provide: Router, useValue: { events: new Subject<any>().asObservable() } }
      ]
    }).compileComponents();
  });

  afterEach(() => {
    ModalComponent.currentModel.next({ name: '', data: null });
    invoker.remove();
  });

  it('opens a named dialog with keyboard-operable disclosures and restores focus to the token invoker on Escape', () => {
    const fixture = TestBed.createComponent(TokenDetail);
    fixture.detectChanges();

    invoker.focus();
    ModalComponent.currentModel.next({
      name: 'token-detail',
      data: {
        token: { name: 'Sample NFT', contractAddress: 'KT1Sample', id: '1', symbol: 'NFT' },
        invoker
      }
    });
    fixture.detectChanges();

    const dialog = fixture.nativeElement.querySelector('dialog') as HTMLDialogElement;
    const moreInfoButton = dialog.querySelector('button.more-info') as HTMLButtonElement;

    expect(dialog.open).toBeTrue();
    expect(dialog.getAttribute('aria-labelledby')).toBe('token-detail-title');
    expect(moreInfoButton.getAttribute('aria-expanded')).toBe('false');

    moreInfoButton.click();
    fixture.detectChanges();
    expect(moreInfoButton.getAttribute('aria-expanded')).toBe('true');

    dialog.dispatchEvent(new Event('cancel', { cancelable: true }));
    fixture.detectChanges();

    expect(dialog.open).toBeFalse();
    expect(document.activeElement).toBe(invoker);
  });

  it('restores focus to a logical successor when the original token invoker is removed before dismissal', () => {
    const section = document.createElement('section');
    const fallbackButton = document.createElement('button');
    fallbackButton.type = 'button';
    fallbackButton.textContent = 'Section action';
    const row = document.createElement('app-nfts-token');
    const removableInvoker = document.createElement('div');
    removableInvoker.setAttribute('role', 'button');
    removableInvoker.tabIndex = 0;
    removableInvoker.textContent = 'Removed NFT';
    row.appendChild(removableInvoker);
    section.appendChild(fallbackButton);
    section.appendChild(row);
    document.body.appendChild(section);

    try {
      const fixture = TestBed.createComponent(TokenDetail);
      fixture.detectChanges();

      removableInvoker.focus();
      ModalComponent.currentModel.next({
        name: 'token-detail',
        data: {
          token: { name: 'Removed NFT', contractAddress: 'KT1Sample', id: '2', symbol: 'NFT' },
          invoker: removableInvoker
        }
      });
      fixture.detectChanges();

      row.remove();

      const dialog = fixture.nativeElement.querySelector('dialog') as HTMLDialogElement;
      dialog.dispatchEvent(new Event('cancel', { cancelable: true }));
      fixture.detectChanges();

      expect(dialog.open).toBeFalse();
      expect(document.activeElement).toBe(fallbackButton);
    } finally {
      section.remove();
    }
  });

  it('restores focus to the tabindex="-1" section heading when the sole NFT invoker is removed', () => {
    const mainContainer = document.createElement('div');
    mainContainer.className = 'main-container';
    const heading = document.createElement('h1');
    heading.tabIndex = -1;
    heading.setAttribute('data-send-fallback', '');
    heading.textContent = 'NFT / Collectibles';
    const filterSpan = document.createElement('span');
    filterSpan.className = 'button';
    filterSpan.textContent = 'ALL';
    const row = document.createElement('app-nfts-token');
    const soleInvoker = document.createElement('div');
    soleInvoker.setAttribute('role', 'button');
    soleInvoker.tabIndex = 0;
    soleInvoker.textContent = 'Only NFT';
    row.appendChild(soleInvoker);
    mainContainer.appendChild(heading);
    mainContainer.appendChild(filterSpan);
    mainContainer.appendChild(row);
    document.body.appendChild(mainContainer);

    try {
      const fixture = TestBed.createComponent(TokenDetail);
      fixture.detectChanges();

      soleInvoker.focus();
      ModalComponent.currentModel.next({
        name: 'token-detail',
        data: {
          token: { name: 'Only NFT', contractAddress: 'KT1Sample', id: '3', symbol: 'NFT' },
          invoker: soleInvoker
        }
      });
      fixture.detectChanges();

      row.remove();

      const dialog = fixture.nativeElement.querySelector('dialog') as HTMLDialogElement;
      dialog.dispatchEvent(new Event('cancel', { cancelable: true }));
      fixture.detectChanges();

      expect(dialog.open).toBeFalse();
      expect(document.activeElement).toBe(heading);
    } finally {
      mainContainer.remove();
    }
  });
});
