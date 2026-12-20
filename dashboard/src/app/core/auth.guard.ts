import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { AuthService } from './auth.service';

export const authenticatedGuard: CanActivateFn = () => {
  const auth = inject(AuthService);
  const router = inject(Router);

  if (auth.currentUser()) {
    return true;
  }
  if (auth.loading()) {
    return new Promise((resolve) => {
      const waitForAuth = () => {
        if (auth.currentUser()) {
          resolve(true);
          return;
        }
        if (!auth.loading()) {
          resolve(router.parseUrl('/'));
          return;
        }
        window.setTimeout(waitForAuth, 25);
      };
      waitForAuth();
    });
  }
  return router.parseUrl('/');
};
