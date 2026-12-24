import { CommonModule } from '@angular/common';
import { NO_ERRORS_SCHEMA } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { MessagesComponent } from './messages.component';
import { MessageService } from '../../../services/message/message.service';
import { TorusService } from '../../../services/torus/torus.service';

describe('MessagesComponent', () => {
  let messageService: { messages: Array<{ type: string; msg: string }> };

  beforeEach(async () => {
    messageService = { messages: [] };
    await TestBed.configureTestingModule({
      imports: [CommonModule],
      declarations: [MessagesComponent],
      schemas: [NO_ERRORS_SCHEMA],
      providers: [
        { provide: MessageService, useValue: messageService },
        { provide: TorusService, useValue: {} }
      ]
    }).compileComponents();
  });

  it('promotes the message container to the top layer via manual popover when messages appear and hides it when empty', () => {
    const fixture = TestBed.createComponent(MessagesComponent);
    fixture.detectChanges();
    const container = fixture.nativeElement.querySelector('.msg-container') as HTMLElement;
    expect(container.getAttribute('popover')).toBe('manual');

    if (!container.showPopover) return;
    expect(container.matches(':popover-open')).toBeFalse();

    messageService.messages.push({ type: 'error', msg: 'Invalid fee' });
    fixture.detectChanges();
    expect(container.matches(':popover-open')).toBeTrue();

    messageService.messages.length = 0;
    fixture.detectChanges();
    expect(container.matches(':popover-open')).toBeFalse();
  });
});
