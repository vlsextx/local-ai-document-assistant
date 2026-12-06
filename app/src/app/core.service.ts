import { Injectable } from '@angular/core';
import { invoke } from '@tauri-apps/api/core';

export interface Health {
  status: string;
}

/** Calls the core through the Rust side of the shell (ADR-0004). */
@Injectable({ providedIn: 'root' })
export class CoreService {
  health(): Promise<Health> {
    return invoke<Health>('core_health');
  }
}
