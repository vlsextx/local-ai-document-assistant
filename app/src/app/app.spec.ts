import { TestBed } from '@angular/core/testing';
import { TranslocoTestingModule } from '@jsverse/transloco';

import en from '../i18n/en.json';
import { App } from './app';
import { CoreService, Health } from './core.service';

async function render(health: () => Promise<Health>): Promise<string> {
  await TestBed.configureTestingModule({
    imports: [
      App,
      TranslocoTestingModule.forRoot({
        langs: { en },
        translocoConfig: { availableLangs: ['en'], defaultLang: 'en' },
        preloadLangs: true,
      }),
    ],
    providers: [{ provide: CoreService, useValue: { health } }],
  }).compileComponents();

  const fixture = TestBed.createComponent(App);
  await fixture.whenStable();
  return (fixture.nativeElement as HTMLElement).textContent?.trim() ?? '';
}

describe('App', () => {
  it('shows that the core is available', async () => {
    expect(await render(() => Promise.resolve({ status: 'ok' }))).toBe(en.core.ok);
  });

  it('shows that the core is unreachable when the call fails', async () => {
    expect(await render(() => Promise.reject(new Error('connection refused')))).toBe(
      en.core.unreachable,
    );
  });
});
