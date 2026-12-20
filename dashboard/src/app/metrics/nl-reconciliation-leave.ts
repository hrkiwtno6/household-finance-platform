export type LeaveReason = 'applying' | 'uncertain' | 'unsaved';

export interface LeaveState {
  applying: boolean;
  uncertain: boolean;
  unsaved: number;
}

export interface LeaveVerdict {
  leave: boolean;
  ask: LeaveReason | null;
}

export function leaveReason(state: LeaveState): LeaveReason | null {
  if (state?.applying === true) {
    return 'applying';
  }
  if (state?.uncertain === true) {
    return 'uncertain';
  }
  const unsaved = state?.unsaved;
  return typeof unsaved === 'number' && Number.isFinite(unsaved) && unsaved > 0 ? 'unsaved' : null;
}

export function leaveVerdict(state: LeaveState, asked: LeaveReason | null): LeaveVerdict {
  const reason = leaveReason(state);
  if (reason === null) {
    return { leave: true, ask: null };
  }
  if (reason === 'applying') {
    return { leave: false, ask: 'applying' };
  }
  return asked === reason ? { leave: true, ask: null } : { leave: false, ask: reason };
}

export function leaveNotice(reason: LeaveReason, unsaved: number): string {
  switch (reason) {
    case 'applying':
      return '登録の応答を待っています。終わるまで、この画面を離れられません。';
    case 'uncertain':
      return '登録できたか、まだ確かめられていません。もう一度操作すると、確かめずに離れます。';
    case 'unsaved':
      return `変更 ${unsaved} 件が保存されていません。もう一度操作すると、保存せずに進みます。`;
  }
}
