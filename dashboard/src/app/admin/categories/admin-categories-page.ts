import { Component } from '@angular/core';
import { AdminPlaceholderComponent } from '../shared/admin-placeholder';

@Component({
  selector: 'app-admin-categories-page',
  standalone: true,
  imports: [AdminPlaceholderComponent],
  template: `
    <app-admin-placeholder section="categories"></app-admin-placeholder>
  `,
})
export class AdminCategoriesPageComponent {}
