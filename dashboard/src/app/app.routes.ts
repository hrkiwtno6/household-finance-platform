import { PartialMatchRouteSnapshot, Router, Routes } from '@angular/router';
import { inject } from '@angular/core';
import { AdminCategorizationPageComponent } from './admin/categorization/admin-categorization-page';
import { AdminCategoriesPageComponent } from './admin/categories/admin-categories-page';
import { AiChatComponent } from './admin/ai-chat/ai-chat';
import { DashboardHomeComponent } from './dashboard-home/dashboard-home';
import { PartnerLedgerComponent } from './dashboard-detail/partner-ledger';
import { MetricsShellComponent } from './metrics/metrics-shell';
import { MetricsSummaryComponent } from './metrics/metrics-summary';
import { MetricsFactorsComponent } from './metrics/metrics-factors';
import { MetricsDailyDetailComponent } from './metrics/metrics-daily-detail';
import { NlReconciliationPageComponent } from './metrics/nl-reconciliation-page';
import { ManualEntryPanelComponent } from './metrics/manual-entry-panel';
import { AdminUsersPageComponent } from './admin/users/admin-users-page';
import { AppShellComponent } from './shell/app-shell';
import { authenticatedGuard } from './core/auth.guard';

function dailyWithScope(scope: 'share' | 'mine') {
  return (redirect: PartialMatchRouteSnapshot) =>
    inject(Router).createUrlTree(['/metrics', 'daily'], {
      queryParams: { ...redirect.queryParams, scope },
    });
}

export const appRoutes: Routes = [
  {
    path: '',
    component: AppShellComponent,
    children: [
      {
        path: '',
        component: DashboardHomeComponent,
        canDeactivate: [(home: DashboardHomeComponent | null) => home?.confirmLeave() ?? true],
      },
      {
        path: 'metrics/daily/import',
        component: NlReconciliationPageComponent,
        canDeactivate: [(page: NlReconciliationPageComponent | null) => page?.confirmLeave() ?? true],
      },
      {
        path: 'metrics',
        component: MetricsShellComponent,
        canDeactivate: [(frame: MetricsShellComponent | null) => frame?.confirmLeave() ?? true],
        children: [
          { path: '', redirectTo: 'summary', pathMatch: 'full' },
          { path: 'summary', component: MetricsSummaryComponent },
          { path: 'factors', component: MetricsFactorsComponent },
          {
            path: 'daily',
            component: MetricsDailyDetailComponent,
            children: [
              { path: 'new', component: ManualEntryPanelComponent, data: { entryScreen: true } },
            ],
          },
        ],
      },
      { path: 'detail/personal/:userId', component: PartnerLedgerComponent },
      { path: 'detail/partner', component: PartnerLedgerComponent },
      { path: 'detail/trend', redirectTo: 'metrics/summary' },
      { path: 'detail/share', redirectTo: dailyWithScope('share') },
      { path: 'detail/mine', redirectTo: dailyWithScope('mine') },
      { path: 'detail/:target', redirectTo: 'metrics/summary' },
      { path: 'admin/users', component: AdminUsersPageComponent },
      { path: 'admin/ai-chat', component: AiChatComponent, canActivate: [authenticatedGuard] },
      { path: 'admin/categorization', component: AdminCategorizationPageComponent, canActivate: [authenticatedGuard] },
      { path: 'admin/categories', component: AdminCategoriesPageComponent, canActivate: [authenticatedGuard] },
    ],
  },
  { path: '**', redirectTo: '' },
];
