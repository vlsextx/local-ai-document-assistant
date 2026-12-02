import { Component, inject, OnInit, signal } from '@angular/core';
import { TranslocoPipe } from '@jsverse/transloco';

import { CoreService } from './core.service';

type CoreStatus = 'checking' | 'ok' | 'unreachable';

@Component({
  imports: [TranslocoPipe],
  selector: 'app-root',
  styleUrl: './app.scss',
  templateUrl: './app.html',
})
export class App implements OnInit {
  private readonly core = inject(CoreService);
  protected readonly status = signal<CoreStatus>('checking');

  async ngOnInit(): Promise<void> {
    try {
      const health = await this.core.health();
      this.status.set(health.status === 'ok' ? 'ok' : 'unreachable');
    } catch {
      this.status.set('unreachable');
    }
  }
}
