import { Injectable } from '@angular/core';
import { Translation, TranslocoLoader } from '@jsverse/transloco';

/** Translation files are bundled with the app, so no request leaves the webview. */
@Injectable({ providedIn: 'root' })
export class BundledTranslocoLoader implements TranslocoLoader {
  async getTranslation(lang: string): Promise<Translation> {
    const file = (await import(`../i18n/${lang}.json`)) as { default: Translation };
    return file.default;
  }
}
