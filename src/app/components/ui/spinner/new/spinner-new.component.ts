import { AfterViewInit, Component, ElementRef, Input } from '@angular/core';

@Component({
  selector: 'app-spinner-new',
  templateUrl: './spinner-new.component.html',
  styleUrls: ['./spinner-new.component.scss'],
  host: { popover: 'manual' }
})
export class SpinnerNewComponent implements AfterViewInit {
  @Input() logo: string;
  constructor(private readonly host: ElementRef<HTMLElement>) {}

  // Native dialogs live in the top layer, so a z-index cannot put the spinner above them.
  ngAfterViewInit(): void {
    this.host.nativeElement.showPopover?.();
  }
}
