import { Component } from '@angular/core';
import { AdminPlaceholderComponent } from '../shared/admin-placeholder';

@Component({
  selector: 'app-admin-categorization-page',
  standalone: true,
  imports: [AdminPlaceholderComponent],
  template: `
    <app-admin-placeholder section="categorization"></app-admin-placeholder>
  `,
})
export class AdminCategorizationPageComponent {}
