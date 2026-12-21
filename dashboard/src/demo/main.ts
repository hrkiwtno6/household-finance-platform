import { provideBrowserGlobalErrorListeners } from '@angular/core';
import { bootstrapApplication } from '@angular/platform-browser';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { provideRouter, withHashLocation, withRouterConfig } from '@angular/router';
import { App } from '../app/app';
import { appRoutes } from '../app/app.routes';
import { demoApi } from './mock-api';

// Use the application itself. Only the transport and static-host routing differ.
bootstrapApplication(App, {
  providers: [
    provideBrowserGlobalErrorListeners(),
    provideHttpClient(withInterceptors([demoApi])),
    provideRouter(
      appRoutes,
      withHashLocation(),
      withRouterConfig({ canceledNavigationResolution: 'computed' }),
    ),
  ],
}).catch(console.error);
