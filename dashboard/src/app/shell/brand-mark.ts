import { Component } from '@angular/core';

@Component({
  selector: 'app-brand-mark',
  standalone: true,
  template: `
    <svg viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <!-- mask の white / black は色ではなく「残す / 抜く」の指示。カードの帯を
           塗り分けではなく抜きで作っているので、単色で描画されても形が残る。 -->
      <mask id="brand-mark-card">
        <rect x="10.7" y="11.3" width="10.6" height="9.6" rx="2.6" fill="white" />
        <rect x="13.1" y="15.1" width="5.8" height="2.2" rx="1.1" fill="black" />
      </mask>
      <circle cx="5.5" cy="8.4" r="3.3" class="person-a" />
      <path
        d="M0.9 20.4c0-2.6 2.1-4.7 4.6-4.7s4.6 2.1 4.6 4.7v4.0c0 1.5-1.2 2.7-2.7 2.7H3.6c-1.5 0-2.7-1.2-2.7-2.7z"
        class="person-a"
      />
      <circle cx="26.5" cy="8.4" r="3.3" class="person-b" />
      <path
        d="M21.9 20.4c0-2.6 2.1-4.7 4.6-4.7s4.6 2.1 4.6 4.7v4.0c0 1.5-1.2 2.7-2.7 2.7h-3.8c-1.5 0-2.7-1.2-2.7-2.7z"
        class="person-b"
      />
      <rect
        x="10.7" y="11.3" width="10.6" height="9.6" rx="2.6"
        class="card"
        mask="url(#brand-mark-card)"
      />
    </svg>
  `,
  styles: [`
    :host {
      display: inline-block;
      width: 32px;
      height: 32px;
    }

    svg {
      display: block;
      width: 100%;
      height: 100%;
    }

    .person-a { fill: var(--color-personal-a); }
    .person-b { fill: var(--color-personal-b); }
    .card { fill: var(--color-shared); }
  `],
})
export class BrandMarkComponent {}
