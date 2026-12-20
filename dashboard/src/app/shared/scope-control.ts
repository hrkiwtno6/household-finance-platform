import { VisibleScope } from '../core/group-display-settings.service';


export type ScopeDivision = VisibleScope;

export interface ScopeControlOption {
  key: ScopeDivision;
  label: string;
  checked: boolean;
}

export function filingIsPossible(scopes: readonly VisibleScope[]): boolean {
  return scopes.length >= 2;
}

const SHARED_LABEL = '共有';

export function scopeControlOptions(
  scopes: readonly VisibleScope[],
  labelOf: (division: ScopeDivision) => string,
  checked?: ReadonlySet<ScopeDivision> | null,
): ScopeControlOption[] {
  if (scopes.length < 2) {
    return [];
  }
  return scopes.map((division) => ({
    key: division,
    label: division === 'share' ? SHARED_LABEL : labelOf(division),
    checked: checked ? checked.has(division) : true,
  }));
}
