import React, { createContext, useContext, useState, useEffect, useCallback, useRef, useMemo } from 'react';
import {
  Branch,
  Commit,
  AuthSettings,
  WorkspaceStatus,
  DemoSimulateResult,
  AssistantMessage,
  AssistantAskResponse,
  AssistantSuggestionItem,
  AssistantSuggestionsResponse,
  AssistantAppliedFilters,
  ReportFilterState,
  DateRangePreset,
} from '../types/api';
import { apiRequest, ApiError, defaultSettings } from '../services/api';

export type TabType = 'history' | 'schema' | 'snapshot' | 'branches' | 'diff' | 'merge' | 'benchmark' | 'rollback' | 'reports';
export type ThemeMode = 'light' | 'dark';

export interface ToastItem {
  id: string;
  message: string;
  type: 'success' | 'error' | 'warning' | 'info';
}

interface AppContextType {
  theme: ThemeMode;
  setTheme: (theme: ThemeMode) => void;
  toggleTheme: () => void;
  activeTab: TabType;
  setActiveTab: (tab: TabType) => void;
  branches: Branch[];
  activeBranch: string | null;
  currentHead: number | null;
  history: Commit[];
  isOnline: boolean;
  safeguardsActive: boolean;
  safeguardsMessage: string;
  settings: AuthSettings;
  updateSettings: (newSettings: Partial<AuthSettings>) => void;
  refreshState: () => Promise<void>;
  diffPair: { from: number | ''; to: number | '' };
  setDiffPair: React.Dispatch<React.SetStateAction<{ from: number | ''; to: number | '' }>>;
  toasts: ToastItem[];
  addToast: (message: string, type?: 'success' | 'error' | 'warning' | 'info', duration?: number) => void;
  removeToast: (id: string) => void;
  isSettingsOpen: boolean;
  setIsSettingsOpen: (open: boolean) => void;
  workspaceStatus: WorkspaceStatus | null;
  isWorkspaceDirty: boolean;
  checkWorkspaceStatus: () => Promise<WorkspaceStatus | null>;
  isDemoModalOpen: boolean;
  setIsDemoModalOpen: (open: boolean) => void;
  suggestedCommitMessage: string;
  setSuggestedCommitMessage: (msg: string) => void;
  executeScenario: (scenario: string, customSql?: string) => Promise<DemoSimulateResult>;
  isSignedIn: boolean;
  systemTimezone: string;
  reportFilters: ReportFilterState;
  setReportFilters: React.Dispatch<React.SetStateAction<ReportFilterState>>;
  applyAssistantScope: (filters: AssistantAppliedFilters) => void;
  openCommitDiff: (commitId: number, parentId: number | null) => void;
  isAssistantOpen: boolean;
  setIsAssistantOpen: (open: boolean) => void;
  assistantMessages: AssistantMessage[];
  assistantDraft: string;
  setAssistantDraft: (draft: string) => void;
  isAskingAssistant: boolean;
  assistantSuggestions: AssistantSuggestionItem[];
  askAssistant: (questionText?: string) => Promise<void>;
  clearAssistantConversation: () => void;
}

const AppContext = createContext<AppContextType | undefined>(undefined);

export const AppProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [theme, setThemeState] = useState<ThemeMode>(
    (localStorage.getItem('datagit_theme') as ThemeMode) || 'light'
  );
  const [activeTab, setActiveTab] = useState<TabType>('history');
  const [branches, setBranches] = useState<Branch[]>([]);
  const [activeBranch, setActiveBranch] = useState<string | null>(null);
  const [currentHead, setCurrentHead] = useState<number | null>(null);
  const [history, setHistory] = useState<Commit[]>([]);
  const [isOnline, setIsOnline] = useState<boolean>(false);
  const [safeguardsActive, setSafeguardsActive] = useState<boolean>(false);
  const [safeguardsMessage, setSafeguardsMessage] = useState<string>('');
  const [settings, setSettings] = useState<AuthSettings>(defaultSettings);
  const [diffPair, setDiffPair] = useState<{ from: number | ''; to: number | '' }>({ from: '', to: '' });
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [isSettingsOpen, setIsSettingsOpen] = useState<boolean>(false);
  const [workspaceStatus, setWorkspaceStatus] = useState<WorkspaceStatus | null>(null);
  const [isWorkspaceDirty, setIsWorkspaceDirty] = useState<boolean>(false);
  const [isDemoModalOpen, setIsDemoModalOpen] = useState<boolean>(false);
  const [suggestedCommitMessage, setSuggestedCommitMessage] = useState<string>('');

  // Shared Reports filters so ReportsTab and Ask DataGit stay synchronized
  const [reportFilters, setReportFilters] = useState<ReportFilterState>({
    mode: 'activity',
    dateRange: 'monthly',
    startDate: '',
    endDate: '',
    selectedBranch: '',
    selectedTable: '',
  });

  // Persistent Ask DataGit assistant state (survives tab switches, starts collapsed)
  const [isAssistantOpen, setIsAssistantOpen] = useState<boolean>(false);
  const [assistantMessages, setAssistantMessages] = useState<AssistantMessage[]>([]);
  const [assistantDraft, setAssistantDraft] = useState<string>('');
  const [isAskingAssistant, setIsAskingAssistant] = useState<boolean>(false);
  const [assistantSuggestions, setAssistantSuggestions] = useState<AssistantSuggestionItem[]>([]);
  const conversationEpochRef = useRef<number>(0);

  const systemTimezone = useMemo(() => {
    try {
      return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
    } catch {
      return 'UTC';
    }
  }, []);

  const isSignedIn = isOnline && !(safeguardsActive && safeguardsMessage.includes('401'));

  const clearAssistantConversation = useCallback(() => {
    conversationEpochRef.current += 1;
    setAssistantMessages([]);
    setAssistantDraft('');
    setIsAskingAssistant(false);
  }, []);

  const setTheme = useCallback((newTheme: ThemeMode) => {
    setThemeState(newTheme);
    localStorage.setItem('datagit_theme', newTheme);
    document.documentElement.setAttribute('data-theme', newTheme);
  }, []);

  const toggleTheme = useCallback(() => {
    setTheme(theme === 'dark' ? 'light' : 'dark');
  }, [theme, setTheme]);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
  }, [theme]);

  const addToast = useCallback((message: string, type: 'success' | 'error' | 'warning' | 'info' = 'info', duration: number = 4500) => {
    const id = `${Date.now()}-${Math.random()}`;
    setToasts((prev) => [...prev, { id, message, type }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, duration);
  }, []);

  const removeToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const updateSettings = useCallback((newSettings: Partial<AuthSettings>) => {
    setSettings((prev) => {
      const merged = { ...prev, ...newSettings };
      const authChanged =
        (newSettings.apiKey !== undefined && newSettings.apiKey !== prev.apiKey) ||
        (newSettings.apiBaseUrl !== undefined && newSettings.apiBaseUrl !== prev.apiBaseUrl);
      if (authChanged) {
        clearAssistantConversation();
        if (!merged.apiKey) {
          setIsAssistantOpen(false);
        }
      }
      localStorage.setItem('datagit_api_key', merged.apiKey);
      localStorage.setItem('datagit_auth_header', merged.authHeaderType);
      localStorage.setItem('datagit_api_base', merged.apiBaseUrl);
      localStorage.setItem('datagit_default_allow_dirty', merged.defaultAllowDirty ? 'true' : 'false');
      localStorage.setItem('datagit_author', merged.author);
      return merged;
    });
  }, [clearAssistantConversation]);

  const refreshState = useCallback(async () => {
    try {
      const branchesData = await apiRequest<Branch[]>('/branches', {}, settings);
      setBranches(branchesData);
      setIsOnline(true);
      setSafeguardsActive(false);

      const active = branchesData.find((b) => b.is_current);
      if (active) {
        setActiveBranch(active.name);
        const head = active.head_commit ?? active.head_commit_id ?? null;
        setCurrentHead(head);
      } else {
        setActiveBranch(null);
        setCurrentHead(null);
      }
    } catch (err) {
      setIsOnline(false);
      const apiErr = err as ApiError;
      if (apiErr.status === 401) {
        setSafeguardsActive(true);
        setSafeguardsMessage('Authentication required (401). Please configure an API key in Auth Settings.');
        clearAssistantConversation();
        setIsAssistantOpen(false);
      } else if (apiErr.status === 403) {
        setSafeguardsActive(true);
        setSafeguardsMessage('DataGit API is operating in Read-Only mode (mutating POST endpoints are blocked).');
      }
    }

    try {
      const historyData = await apiRequest<Commit[]>('/history?limit=50', {}, settings);
      setHistory(Array.isArray(historyData) ? historyData : []);
    } catch (e) {
      console.warn('Could not refresh history:', e);
    }

    try {
      const status = await apiRequest<WorkspaceStatus>('/workspace/status', {}, settings);
      setWorkspaceStatus(status);
      setIsWorkspaceDirty(Boolean(status?.is_dirty));
    } catch (e) {
      console.warn('Could not check workspace status:', e);
    }
  }, [settings]);

  const checkWorkspaceStatus = useCallback(async (): Promise<WorkspaceStatus | null> => {
    try {
      const status = await apiRequest<WorkspaceStatus>('/workspace/status', {}, settings);
      setWorkspaceStatus(status);
      setIsWorkspaceDirty(Boolean(status?.is_dirty));
      return status;
    } catch (e) {
      console.warn('Could not check workspace status:', e);
      return null;
    }
  }, [settings]);

  const executeScenario = useCallback(
    async (scenario: string, customSql?: string): Promise<DemoSimulateResult> => {
      const result = await apiRequest<DemoSimulateResult>(
        '/demo/simulate',
        {
          method: 'POST',
          body: { scenario, custom_sql: customSql },
        },
        settings
      );
      if (result.workspace_status) {
        setWorkspaceStatus(result.workspace_status);
        setIsWorkspaceDirty(Boolean(result.workspace_status.is_dirty));
      }
      if (result.suggested_commit_message) {
        setSuggestedCommitMessage(result.suggested_commit_message);
      }
      await refreshState();
      return result;
    },
    [settings, refreshState]
  );

  useEffect(() => {
    refreshState();
  }, [refreshState]);

  // Fetch suggested questions when signed in
  useEffect(() => {
    if (!isSignedIn) return;
    let cancelled = false;
    const fetchSuggestions = async () => {
      try {
        const res = await apiRequest<AssistantSuggestionsResponse>('/assistant/suggestions', {}, settings);
        if (!cancelled && res && res.suggestions) {
          setAssistantSuggestions(res.suggestions);
        }
      } catch {
        if (!cancelled) {
          setAssistantSuggestions([
            {
              category: 'Exact statistics',
              question: 'How many order rows were updated on main last month?',
              description: 'Reconciles authoritative mutation counts against the reporting engine.',
            },
            {
              category: 'Evidence discovery',
              question: 'Which commits changed the orders schema last month?',
              description: 'Locates relevant commits, DDL operations, and schema alterations.',
            },
            {
              category: 'Explanation',
              question: 'Which commits contributed most to the spike in order updates?',
              description: 'Identifies mutation surges and isolates the driving commits.',
            },
          ]);
        }
      }
    };
    fetchSuggestions();
    return () => {
      cancelled = true;
    };
  }, [isSignedIn, settings]);

  const askAssistant = useCallback(
    async (questionText?: string) => {
      const q = (questionText !== undefined ? questionText : assistantDraft).trim();
      if (!q || isAskingAssistant) return;

      const epoch = conversationEpochRef.current;
      const nowIso = new Date().toISOString();
      const userMessage: AssistantMessage = {
        id: `user-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        role: 'user',
        content: q,
        timestamp: nowIso,
      };

      setAssistantMessages((prev) => [...prev, userMessage]);
      if (questionText === undefined) {
        setAssistantDraft('');
      }
      setIsAskingAssistant(true);

      // On Reports, use current report filters as defaults; on other pages, use assistant's normal defaults
      const contextFilters =
        activeTab === 'reports'
          ? {
              branch: reportFilters.selectedBranch || null,
              table: reportFilters.selectedTable || null,
              date_range: reportFilters.dateRange,
              start_date: reportFilters.startDate || null,
              end_date: reportFilters.endDate || null,
              timezone: systemTimezone,
            }
          : {
              timezone: systemTimezone,
            };

      try {
        const res = await apiRequest<AssistantAskResponse>(
          '/assistant/ask',
          {
            method: 'POST',
            body: {
              question: q,
              context_filters: contextFilters,
            },
          },
          settings
        );

        if (conversationEpochRef.current !== epoch) return;

        const assistantMsg: AssistantMessage = {
          id: `assistant-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          role: 'assistant',
          content: res.answer,
          timestamp: new Date().toISOString(),
          response: res,
        };
        setAssistantMessages((prev) => [...prev, assistantMsg]);
      } catch (err: unknown) {
        if (conversationEpochRef.current !== epoch) return;
        const msg = (err as Error).message || 'Failed to query Ask DataGit assistant';
        const errorMsgItem: AssistantMessage = {
          id: `assistant-err-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          role: 'assistant',
          content: msg,
          timestamp: new Date().toISOString(),
          error: msg,
        };
        setAssistantMessages((prev) => [...prev, errorMsgItem]);
        addToast(msg, 'error');
      } finally {
        if (conversationEpochRef.current === epoch) {
          setIsAskingAssistant(false);
        }
      }
    },
    [assistantDraft, isAskingAssistant, activeTab, reportFilters, systemTimezone, settings, addToast]
  );

  const applyAssistantScope = useCallback(
    (filters: AssistantAppliedFilters) => {
      setReportFilters((prev) => {
        let nextMode = prev.mode;
        if (filters.table) {
          nextMode = 'data_schema';
        }
        if (filters.metric === 'merges') {
          nextMode = 'merge_conflict';
        } else if (filters.metric === 'commits') {
          nextMode = 'activity';
        }

        const nextDateRange: DateRangePreset =
          filters.date_range && ['weekly', 'monthly', 'custom'].includes(filters.date_range)
            ? (filters.date_range as DateRangePreset)
            : prev.dateRange;

        return {
          mode: nextMode,
          dateRange: nextDateRange,
          startDate: filters.start_date || '',
          endDate: filters.end_date || '',
          selectedBranch: filters.branch || '',
          selectedTable: filters.table || '',
        };
      });
      setActiveTab('reports');
      addToast('Applied assistant scope to Reports', 'info');
    },
    [addToast]
  );

  const openCommitDiff = useCallback((commitId: number, parentId: number | null) => {
    setDiffPair({ from: parentId ?? commitId, to: commitId });
    setActiveTab('diff');
  }, []);

  return (
    <AppContext.Provider
      value={{
        theme,
        setTheme,
        toggleTheme,
        activeTab,
        setActiveTab,
        branches,
        activeBranch,
        currentHead,
        history,
        isOnline,
        safeguardsActive,
        safeguardsMessage,
        settings,
        updateSettings,
        refreshState,
        diffPair,
        setDiffPair,
        toasts,
        addToast,
        removeToast,
        isSettingsOpen,
        setIsSettingsOpen,
        workspaceStatus,
        isWorkspaceDirty,
        checkWorkspaceStatus,
        isDemoModalOpen,
        setIsDemoModalOpen,
        suggestedCommitMessage,
        setSuggestedCommitMessage,
        executeScenario,
        isSignedIn,
        systemTimezone,
        reportFilters,
        setReportFilters,
        applyAssistantScope,
        openCommitDiff,
        isAssistantOpen,
        setIsAssistantOpen,
        assistantMessages,
        assistantDraft,
        setAssistantDraft,
        isAskingAssistant,
        assistantSuggestions,
        askAssistant,
        clearAssistantConversation,
      }}
    >
      {children}
    </AppContext.Provider>
  );
};

export const useApp = () => {
  const context = useContext(AppContext);
  if (!context) throw new Error('useApp must be used within an AppProvider');
  return context;
};
