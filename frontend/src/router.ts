import { useSyncExternalStore } from 'react';
import type { AppRoute } from './types/factory';

/** A screen of the app, addressable by a link: `#/tickets/<id>`, `#/configuration/<section>`. */
export interface Route {
  view: AppRoute;
  /** The selected ticket (tickets, executions) or configuration section. */
  param?: string;
}

const VIEWS: AppRoute[] = ['tickets', 'plans', 'executions', 'configuration'];
const DEFAULT: Route = { view: 'tickets' };

/** Only `#/…` hashes are routes: the `#token=…` bootstrap link is handled by authenticate(). */
export function parseRoute(hash: string): Route {
  if (!hash.startsWith('#/')) return DEFAULT;
  const [view, ...rest] = hash.slice(2).split('/');
  if (!VIEWS.includes(view as AppRoute)) return DEFAULT;
  const raw = rest.join('/');
  let param: string | undefined;
  try {
    param = raw ? decodeURIComponent(raw) : undefined;
  } catch {
    param = undefined;
  }
  return { view: view as AppRoute, param };
}

export function routeHref(route: Route): string {
  return `#/${route.view}${route.param ? '/' + encodeURIComponent(route.param) : ''}`;
}

const listeners = new Set<() => void>();
let current = parseRoute(typeof location === 'undefined' ? '' : location.hash);

function update() {
  const next = parseRoute(location.hash);
  if (next.view === current.view && next.param === current.param) return;
  current = next;
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  if (!listeners.size) {
    window.addEventListener('hashchange', update);
    window.addEventListener('popstate', update);
  }
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
    if (!listeners.size) {
      window.removeEventListener('hashchange', update);
      window.removeEventListener('popstate', update);
    }
  };
}

/** Goes to a screen; `replace` keeps the browser history free of selection changes. */
export function navigate(route: Route, { replace = false } = {}) {
  const href = routeHref(route);
  if (location.hash === href) return;
  if (replace) history.replaceState(null, '', href);
  else history.pushState(null, '', href);
  update();
}

export function useRoute(): Route {
  return useSyncExternalStore(subscribe, () => current, () => DEFAULT);
}
