import { environment } from '../../environments/environment';

const baseUrl = environment.apiBaseUrl.replace(/\/+$/, '');

export function apiUrl(path: `/${string}`): string {
  return `${baseUrl}${path}`;
}
