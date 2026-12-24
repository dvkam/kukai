import { Component, DoCheck, ElementRef, OnDestroy, ViewChild } from '@angular/core';
import { MessageService } from '../../../services/message/message.service';
import { TorusService } from '../../../services/torus/torus.service';

@Component({
  selector: 'app-messages',
  templateUrl: './messages.component.html',
  styleUrls: ['../../../../scss/components/ui/messages/messages.component.scss']
})
export class MessagesComponent implements DoCheck, OnDestroy {
  @ViewChild('container') private container?: ElementRef<HTMLElement>;
  private lastMessageCount = 0;

  constructor(public messageService: MessageService, public torusService: TorusService) {}

  // Native dialogs live in the top layer, so promote the toast container as a manual popover
  // whenever messages are shown and hide it once empty.
  ngDoCheck(): void {
    const count = this.messageService.messages.length;
    if (count === this.lastMessageCount) return;
    const prevCount = this.lastMessageCount;
    this.lastMessageCount = count;
    const el = this.container?.nativeElement;
    if (!el?.showPopover) return;
    try {
      if (count > 0) {
        if (count > prevCount && el.matches(':popover-open')) {
          el.hidePopover();
        }
        if (!el.matches(':popover-open')) {
          el.showPopover();
        }
      } else if (el.matches(':popover-open')) {
        el.hidePopover();
      }
    } catch {
      // Ignore if disconnected or unsupported in the current environment.
    }
  }

  ngOnDestroy(): void {
    const el = this.container?.nativeElement;
    try {
      if (el?.hidePopover && el.matches(':popover-open')) {
        el.hidePopover();
      }
    } catch {
      // Ignore teardown errors.
    }
  }
}
