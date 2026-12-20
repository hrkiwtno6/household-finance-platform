import { CommonModule } from '@angular/common';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ApiService } from '../../core/api';

type ChatProvider = 'codex' | 'gemini';
type ChatRole = 'assistant' | 'user';

interface ProviderOption {
  key: ChatProvider;
  label: string;
  description: string;
  modelHint: string;
}

interface ChatMessage {
  id: number;
  role: ChatRole;
  provider?: ChatProvider;
  text: string;
}

const PROVIDERS: ProviderOption[] = [
  {
    key: 'codex',
    label: 'Codex',
    description: '実装方針、SQL、バッチ調査、UI修正の相談に使う想定です。',
    modelHint: 'コード・プロジェクト情報',
  },
  {
    key: 'gemini',
    label: 'Gemini',
    description: '長い明細メモや月次レポートの要約、別観点のレビューに使う想定です。',
    modelHint: '分析・長文',
  },
];

@Component({
  selector: 'app-ai-chat',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <section class="ai-chat-shell">
      <div class="chat-heading">
        <div>
          <p class="eyebrow">AI相談</p>
          <h2>AIに相談</h2>
          <p class="lead">共有支払いの調査、仕分けルール、バッチ実行結果をAIに相談するための管理画面です。</p>
        </div>
        <div class="integration-state">
          <span class="state-dot"></span>
          API接続済み
        </div>
      </div>

      <div class="chat-layout">
        <aside class="provider-panel" aria-label="AIサービス設定">
          <div>
            <p class="panel-label">AIサービス</p>
            <div class="provider-switch" role="group" aria-label="AIサービスを選択">
              <button
                *ngFor="let provider of providers"
                type="button"
                class="provider-button"
                [class.provider-button--active]="selectedProvider() === provider.key"
                (click)="selectProvider(provider.key)"
              >
                <span>{{ provider.label }}</span>
                <small>{{ provider.modelHint }}</small>
              </button>
            </div>
          </div>

          <div class="provider-detail">
            <p class="panel-label">選択中</p>
            <h3>{{ selectedProviderMeta().label }}</h3>
            <p>{{ selectedProviderMeta().description }}</p>
          </div>

        </aside>

        <section class="conversation-panel" aria-label="AIとの会話">
          <div class="conversation-toolbar">
            <div>
              <p class="panel-label">会話</p>
              <h3>{{ selectedProviderMeta().label }} アシスタント</h3>
            </div>
            <button type="button" class="clear-button" (click)="resetChat()">会話をリセット</button>
          </div>

          <div class="message-list" aria-live="polite">
            <article
              *ngFor="let message of messages()"
              class="message"
              [class.message--user]="message.role === 'user'"
            >
              <div class="message-avatar" [class.message-avatar--user]="message.role === 'user'">
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path *ngIf="message.role === 'assistant'" d="M5 9.5C5 7 7 5 9.5 5h5C17 5 19 7 19 9.5v3C19 15 17 17 14.5 17H12l-3.5 3v-3C6.6 16.6 5 14.8 5 12.7V9.5Z"></path>
                  <path *ngIf="message.role === 'user'" d="M12 12.2a4.1 4.1 0 1 0 0-8.2 4.1 4.1 0 0 0 0 8.2Zm-7 8.1c1.1-4.1 3.7-6.2 7-6.2s5.9 2.1 7 6.2H5Z"></path>
                </svg>
              </div>
              <div class="message-body">
                <div class="message-meta">
                  <span>{{ message.role === 'user' ? 'あなた' : providerLabel(message.provider) }}</span>
                </div>
                <p>{{ message.text }}</p>
              </div>
            </article>
          </div>

          <form class="composer" (ngSubmit)="sendMessage()">
            <label for="ai-chat-input">メッセージ</label>
            <div class="composer-row">
              <textarea
                id="ai-chat-input"
                name="message"
                rows="3"
                [(ngModel)]="draft"
                placeholder="例: 今月の共有支払いで、手動変更がDB同期で戻らないか確認したい"
              ></textarea>
              <button type="submit" [disabled]="isSending() || !draft.trim()">{{ isSending() ? '送信中...' : '送信' }}</button>
            </div>
            @if (errorMessage()) {
              <p>{{ errorMessage() }}</p>
            }
          </form>
        </section>
      </div>
    </section>
  `,
  styles: [`
    :host {
      color: var(--color-on-surface);
    }

    .ai-chat-shell {
      display: grid;
      gap: 20px;
    }

    .chat-heading {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      border-radius: 24px;
      border: 1px solid var(--color-outline-variant);
      background: var(--color-surface);
      padding: 24px;
    }

    .eyebrow,
    .panel-label {
      margin: 0 0 8px;
      text-transform: uppercase;
      letter-spacing: var(--tracking-eyebrow);
      font-size: 0.72rem;
      font-weight: var(--font-weight-semibold);
      color: var(--ink-muted);
    }

    h2,
    h3,
    p {
      margin: 0;
    }

    h2 {
      color: var(--ink-strong);
      font-size: clamp(1.7rem, 3vw, 2.4rem);
      font-weight: var(--font-weight-bold);
    }

    h3 {
      color: var(--ink-strong);
      font-weight: var(--font-weight-bold);
    }

    .lead {
      margin-top: 10px;
      max-width: 62ch;
      color: var(--ink-muted);
      line-height: 1.7;
    }

    .integration-state {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      color: var(--ink-strong);
      font-weight: var(--font-weight-semibold);
    }

    .state-dot {
      width: 8px;
      height: 8px;
      border-radius: 999px;
      background: var(--color-primary);
    }

    .chat-layout {
      display: grid;
      grid-template-columns: minmax(260px, 0.78fr) minmax(0, 1.6fr);
      gap: 18px;
    }

    .provider-panel,
    .conversation-panel {
      border-radius: 24px;
      border: 1px solid var(--color-outline-variant);
      background: var(--color-surface);
    }

    .provider-panel {
      display: grid;
      gap: 18px;
      padding: 20px;
    }

    .provider-switch {
      display: grid;
      gap: 10px;
    }

    .provider-button {
      display: grid;
      gap: 4px;
      width: 100%;
      border: 1px solid var(--color-outline);
      border-radius: 18px;
      background: var(--color-surface);
      color: var(--ink-strong);
      padding: 14px;
      text-align: left;
      cursor: pointer;
    }

    .provider-button:hover,
    .provider-button:focus-visible {
      border-color: var(--color-outline);
      background-image: linear-gradient(
        rgba(var(--color-primary-rgb), var(--state-hover-opacity)),
        rgba(var(--color-primary-rgb), var(--state-hover-opacity))
      );
    }

    .provider-button:active {
      background-image: linear-gradient(
        rgba(var(--color-primary-rgb), var(--state-pressed-opacity)),
        rgba(var(--color-primary-rgb), var(--state-pressed-opacity))
      );
    }

    .provider-button--active {
      border-color: var(--color-primary);
      background-color: var(--color-primary-container);
      background-image: none;
      color: var(--color-on-primary-container);
      border-left: 3px solid var(--color-primary);
    }

    .provider-button:disabled {
      cursor: not-allowed;
      opacity: var(--state-disabled-content-opacity);
    }

    .provider-button span {
      font-weight: var(--font-weight-bold);
    }

    .provider-button small {
      color: var(--ink-muted);
    }

    .provider-detail {
      border-top: 1px solid var(--color-outline-variant);
      padding-top: 18px;
    }

    .provider-detail p {
      color: var(--ink-muted);
      line-height: 1.65;
      font-size: 0.9rem;
    }

    .conversation-panel {
      display: grid;
      grid-template-rows: auto minmax(360px, 1fr) auto;
      min-height: 590px;
      overflow: hidden;
    }

    .conversation-toolbar {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 16px;
      padding: 20px;
      border-bottom: 1px solid var(--color-outline-variant);
    }

    .clear-button,
    .composer button {
      border: 1px solid var(--color-outline);
      border-radius: 999px;
      background: var(--color-primary);
      color: var(--color-on-primary);
      padding: 10px 16px;
      font-size: 0.88rem;
      font-weight: var(--font-weight-semibold);
      cursor: pointer;
    }

    .clear-button {
      background: var(--color-surface);
      color: var(--ink-strong);
    }

    .composer button:disabled {
      cursor: not-allowed;
      opacity: 0.45;
    }

    .message-list {
      display: grid;
      gap: 16px;
      padding: 20px;
      overflow: auto;
      background: var(--color-surface-container);
    }

    .message {
      display: grid;
      grid-template-columns: 36px minmax(0, 1fr);
      gap: 12px;
      max-width: 82%;
    }

    .message--user {
      justify-self: end;
      grid-template-columns: minmax(0, 1fr) 36px;
    }

    .message--user .message-avatar {
      grid-column: 2;
      grid-row: 1;
    }

    .message--user .message-body {
      grid-column: 1;
      grid-row: 1;
      background: var(--color-primary);
      color: var(--color-on-primary);
    }

    .message-avatar {
      width: 36px;
      height: 36px;
      display: grid;
      place-items: center;
      border-radius: 999px;
      background: var(--color-surface-container);
      color: var(--color-on-surface-variant);
    }

    .message-avatar--user {
      background: var(--color-personal-a-container);
      color: var(--color-on-personal-a-container);
    }

    .message-avatar svg {
      width: 20px;
      height: 20px;
      fill: currentColor;
    }

    .message-body {
      border-radius: 18px;
      background: var(--color-surface);
      border: 1px solid var(--color-outline-variant);
      padding: 13px 15px;
      color: var(--ink-strong);
    }

    .message-meta {
      margin-bottom: 5px;
      color: inherit;
      opacity: 0.68;
      font-size: 0.74rem;
      font-weight: var(--font-weight-semibold);
    }

    .message-body p {
      line-height: 1.65;
      white-space: pre-wrap;
    }

    .composer {
      display: grid;
      gap: 8px;
      padding: 18px 20px 20px;
      border-top: 1px solid var(--color-outline-variant);
      background: var(--color-surface);
    }

    .composer-row {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      gap: 12px;
      align-items: end;
    }

    textarea {
      width: 100%;
      resize: vertical;
      min-height: 74px;
      max-height: 180px;
      border: 1px solid var(--color-outline);
      border-radius: 18px;
      background: var(--color-surface);
      padding: 13px 14px;
      color: var(--ink-strong);
      line-height: 1.55;
    }

    textarea:focus {
      border-color: var(--color-outline);
      outline: none;
    }

    @media (max-width: 840px) {
      .chat-heading,
      .conversation-toolbar {
        flex-direction: column;
        align-items: flex-start;
      }

      .chat-layout {
        grid-template-columns: minmax(0, 1fr);
      }

      .conversation-panel {
        min-height: 560px;
      }

      .message {
        max-width: 100%;
      }
    }

    @media (max-width: 560px) {
      .composer-row {
        grid-template-columns: minmax(0, 1fr);
      }
    }
  `],
})
export class AiChatComponent {
  private readonly api = inject(ApiService);
  protected readonly providers = PROVIDERS;
  protected readonly selectedProvider = signal<ChatProvider>('codex');
  protected readonly isSending = signal(false);
  private conversation = 0;
  protected readonly errorMessage = signal<string | null>(null);
  protected draft = '';
  protected readonly messages = signal<ChatMessage[]>([
    {
      id: 1,
      role: 'assistant',
      provider: 'codex',
      text: '現在の支払いデータについて、CodexまたはGeminiに相談できます。',
    },
  ]);

  protected readonly selectedProviderMeta = computed(() => {
    return this.providers.find((provider) => provider.key === this.selectedProvider()) ?? this.providers[0];
  });

  protected selectProvider(provider: ChatProvider): void {
    this.selectedProvider.set(provider);
  }

  protected providerLabel(provider: ChatProvider | undefined): string {
    return provider === 'gemini' ? 'Gemini' : 'Codex';
  }

  protected sendMessage(): void {
    const text = this.draft.trim();
    if (!text) {
      return;
    }

    const provider = this.selectedProvider();
    const current = this.messages();
    const conversation = this.conversation;
    this.isSending.set(true);
    this.errorMessage.set(null);
    this.draft = '';
    this.messages.set([
      ...current,
      { id: current.length + 1, role: 'user', text },
    ]);

    this.api.sendChatMessage({ provider, message: text }).subscribe({
      next: (result) => {
        if (conversation !== this.conversation) return;
        const latest = this.messages();
        this.messages.set([
          ...latest,
          {
            id: latest.length + 1,
            role: 'assistant',
            provider: result.provider,
            text: result.response,
          },
        ]);
        this.isSending.set(false);
      },
      error: (err) => {
        if (conversation !== this.conversation) return;
        console.error('Failed to send AI chat message', err);
        this.errorMessage.set('AIチャットAPIの呼び出しに失敗しました。APIキーとサーバーログを確認してください。');
        this.isSending.set(false);
      },
    });
  }

  protected resetChat(): void {
    this.conversation += 1;
    this.isSending.set(false);
    this.messages.set([
      {
        id: 1,
        role: 'assistant',
        provider: this.selectedProvider(),
        text: `${this.selectedProviderMeta().label} のモック会話を開始しました。質問を入力してください。`,
      },
    ]);
    this.draft = '';
    this.errorMessage.set(null);
  }
}
