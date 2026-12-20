import { GroupDisplaySettingsService } from '../core/group-display-settings.service';
import { UserProfileService } from '../core/user-profile.service';

export interface HouseholdMember {
  userId: string;
  label: string;
}

export function householdMembers(display: GroupDisplaySettingsService, profile: UserProfileService): HouseholdMember[] {
  profile.ensureLoaded();
  const self = display.selfUserId();
  const ids = [self, ...display.members().map((member) => member.user_id).filter((id) => id !== self)];
  return ids.map((userId) => ({ userId, label: profile.displayName(userId) }));
}
