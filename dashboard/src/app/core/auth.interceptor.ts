import { HttpInterceptorFn } from '@angular/common/http';
import { DEV_AUTH_EMAIL_STORAGE_KEY } from './auth.service';
import { environment } from '../../environments/environment';

export const devAuthHeaderInterceptor: HttpInterceptorFn = (req, next) => {
  if (!environment.localAuthEnabled) {
    return next(req);
  }
  const email = window.localStorage.getItem(DEV_AUTH_EMAIL_STORAGE_KEY);
  if (!email) {
    return next(req);
  }
  return next(req.clone({
    setHeaders: {
      'X-Dev-Auth-Email': email,
    },
  }));
};
