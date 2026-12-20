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
});
