import React, { useEffect, useRef } from 'react';
import {
  Sparkles,
  Search,
  X,
  ArrowRight,
  ExternalLink,
  CheckCircle2,
  AlertTriangle,
  Info,
  Trash2,
  MessageSquare,
} from 'lucide-react';
import { useApp } from '../context/AppContext';

export const AskDataGitDrawer: React.FC = () => {
  const {
    isSignedIn,
    activeTab,
    reportFilters,
    systemTimezone,
    isAssistantOpen,
    setIsAssistantOpen,
    assistantMessages,
    assistantDraft,
    setAssistantDraft,
    isAskingAssistant,
    assistantSuggestions,
    askAssistant,
    clearAssistantConversation,
    applyAssistantScope,
    openCommitDiff,
  } = useApp();

  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (isAssistantOpen) {
      messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
  }, [assistantMessages, isAskingAssistant, isAssistantOpen]);

  useEffect(() => {
    if (isAssistantOpen) {
      const timer = setTimeout(() => {
        inputRef.current?.focus();
      }, 60);
      return () => clearTimeout(timer);
    }
  }, [isAssistantOpen]);

  // Only render on signed-in pages
  if (!isSignedIn) {
    return null;
  }

  const renderInlineLinks = (segment: string, keyPrefix: string) => {
    const linkParts = segment.split(/(\[[^\]]+\]\(\/diff\/\d+\/\d+\))/g);
    return linkParts.map((sub, sIdx) => {
      const linkMatch = sub.match(/^\[([^\]]+)\]\(\/diff\/(\d+)\/(\d+)\)$/);
      if (linkMatch) {
        const label = linkMatch[1];
        const fromId = parseInt(linkMatch[2], 10);
        const toId = parseInt(linkMatch[3], 10);
        return (
          <button
            key={`${keyPrefix}-${sIdx}`}
            type="button"
            className="ask-inline-diff-link"
            onClick={() => openCommitDiff(toId, fromId)}
            title={`Inspect diff #${fromId} -> #${toId}`}
          >
            {label}
          </button>
        );
      }
      return sub;
    });
  };

  // Render markdown-like text with clickable commit diff citations like [#1](/diff/1/1) or [Commit #1](/diff/1/1)
  const renderFormattedAnswer = (text: string) => {
    const lines = text.split('\n');
    return (
      <div className="ask-answer-body">
        {lines.map((line, idx) => {
          if (!line.trim()) {
            return <div key={idx} style={{ height: '6px' }} />;
          }
          const parts = line.split(/(\[[^\]]+\]\(\/diff\/\d+\/\d+\)|\*\*.*?\*\*|`.*?`)/g);
          return (
            <p key={idx} style={{ margin: '4px 0' }}>
              {parts.map((part, pIdx) => {
                if (part.match(/^\[[^\]]+\]\(\/diff\/\d+\/\d+\)$/)) {
                  return renderInlineLinks(part, `${idx}-${pIdx}`);
                }
                if (part.startsWith('**') && part.endsWith('**')) {
                  return <strong key={pIdx}>{renderInlineLinks(part.slice(2, -2), `${idx}-${pIdx}-b`)}</strong>;
                }
                if (part.startsWith('`') && part.endsWith('`')) {
                  return (
                    <code
                      key={pIdx}
                      className="font-mono"
                      style={{
                        backgroundColor: 'var(--bg-card)',
                        padding: '2px 5px',
                        borderRadius: '4px',
                        fontSize: '0.8125rem',
                      }}
                    >
                      {part.slice(1, -1)}
                    </code>
                  );
                }
                return part;
              })}
            </p>
          );
        })}
      </div>
    );
  };

  return (
    <div className="ask-floating-root" data-testid="ask-datagit-root">
      {/* Collapsed Bottom-Right Launcher */}
      {!isAssistantOpen && (
        <button
          type="button"
          className="ask-floating-launcher"
          onClick={() => setIsAssistantOpen(true)}
          aria-label="Open Ask DataGit assistant"
          data-testid="ask-datagit-launcher"
        >
          <Sparkles size={18} />
          <span className="ask-launcher-label">Ask DataGit</span>
          {isAskingAssistant && <span className="ask-launcher-spinner" aria-hidden="true" />}
          {!isAskingAssistant && assistantMessages.length > 0 && (
            <span className="ask-launcher-count">{assistantMessages.length}</span>
          )}
        </button>
      )}

      {/* Expanded Floating Chat Drawer */}
      {isAssistantOpen && (
        <aside
          className="ask-floating-drawer"
          role="dialog"
          aria-label="Ask DataGit Read-Only RAG Assistant"
          data-testid="ask-datagit-drawer"
        >
          {/* Drawer Header */}
          <div className="ask-drawer-header">
            <div className="ask-datagit-title-group">
              <h3 className="ask-datagit-title">
                <Sparkles size={17} color="#6366f1" />
                <span>Ask DataGit</span>
              </h3>
              <span className="ask-datagit-badge">Read-Only</span>
            </div>

            <div className="ask-drawer-actions">
              {assistantMessages.length > 0 && (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={clearAssistantConversation}
                  title="Clear conversation"
                  aria-label="Clear conversation"
                  style={{ padding: '4px 8px' }}
                >
                  <Trash2 size={13} />
                </button>
              )}
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setIsAssistantOpen(false)}
                title="Collapse Ask DataGit"
                aria-label="Collapse Ask DataGit"
                style={{ padding: '4px 8px' }}
              >
                <X size={15} />
              </button>
            </div>
          </div>

          {/* Context Defaults Bar */}
          <div className="ask-context-banner">
            {activeTab === 'reports' ? (
              <>
                <span className="ask-context-tag active">Reports Context</span>
                <span>
                  Defaults: Branch <strong>{reportFilters.selectedBranch || 'All'}</strong> • Table{' '}
                  <strong>{reportFilters.selectedTable || 'All'}</strong> • Window{' '}
                  <strong>{reportFilters.dateRange}</strong> ({systemTimezone})
                </span>
              </>
            ) : (
              <>
                <span className="ask-context-tag">Global Defaults</span>
                <span>
                  Branch <strong>All</strong> • Table <strong>All</strong> • Window{' '}
                  <strong>monthly</strong> ({systemTimezone})
                </span>
              </>
            )}
          </div>

          {/* Scrollable Messages Area */}
          <div className="ask-drawer-messages">
            {assistantMessages.length === 0 && (
              <div className="ask-empty-state">
                <div className="ask-empty-icon">
                  <MessageSquare size={22} color="#6366f1" />
                </div>
                <p className="ask-empty-title">Ask questions about your database history</p>
                <p className="ask-empty-desc">
                  Query exact report totals, discover schema-changing commits, or explain mutation spikes.
                </p>

                <div className="ask-suggestions-container">
                  <span className="ask-suggestions-label">Suggested Questions:</span>
                  <div className="ask-suggestions-grid">
                    {assistantSuggestions.map((item, idx) => (
                      <button
                        key={idx}
                        type="button"
                        className="ask-suggestion-btn"
                        onClick={() => askAssistant(item.question)}
                        disabled={isAskingAssistant}
                        title={item.description}
                      >
                        <span className="ask-suggestion-cat">{item.category}:</span>
                        <span>&ldquo;{item.question}&rdquo;</span>
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            )}

            {assistantMessages.map((msg) => (
              <div key={msg.id} className={`ask-msg-item ask-msg-${msg.role}`}>
                {msg.role === 'user' ? (
                  <div className="ask-user-bubble">{msg.content}</div>
                ) : msg.error ? (
                  <div className="alert alert-danger" style={{ fontSize: '0.8125rem', margin: 0 }}>
                    <AlertTriangle size={15} className="mr-2 inline" />
                    {msg.error}
                  </div>
                ) : msg.response ? (
                  <div className="ask-result-panel" style={{ marginTop: 0 }}>
                    {/* Ambiguity clarification banner */}
                    {msg.response.clarification_needed && (
                      <div className="ask-clarification-box">
                        <AlertTriangle size={16} color="#f59e0b" />
                        <span>
                          <strong>Ambiguity Detected:</strong> {msg.response.clarification_needed}
                        </span>
                      </div>
                    )}

                    {/* Effective Scope Bar */}
                    <div className="ask-scope-row">
                      <div className="ask-scope-chips">
                        <span className="ask-scope-chip" style={{ borderColor: '#6366f1', color: '#6366f1' }}>
                          Type: <strong>{msg.response.question_type.replace('_', ' ').toUpperCase()}</strong>
                        </span>
                        <span className="ask-scope-chip">
                          Branch: <strong>{msg.response.applied_filters.branch || 'All Reachable'}</strong>
                        </span>
                        <span className="ask-scope-chip">
                          Table: <strong>{msg.response.applied_filters.table || 'All'}</strong>
                        </span>
                        <span className="ask-scope-chip">
                          Window: <strong>{msg.response.applied_filters.date_range}</strong>
                        </span>
                        {msg.response.applied_filters.metric !== 'all' && (
                          <span className="ask-scope-chip">
                            Metric: <strong>{msg.response.applied_filters.metric}</strong>
                          </span>
                        )}
                      </div>

                      <button
                        type="button"
                        className="ask-apply-scope-btn"
                        onClick={() => applyAssistantScope(msg.response!.applied_filters)}
                        title="Open Reports with these filters applied"
                      >
                        <span>Apply Scope to Reports</span>
                        <ArrowRight size={13} />
                      </button>
                    </div>

                    {/* Formatted Answer */}
                    {renderFormattedAnswer(msg.response.answer)}

                    {/* Evidence Citations */}
                    {msg.response.evidence && msg.response.evidence.length > 0 && (
                      <div className="ask-evidence-section">
                        <div className="ask-evidence-header">
                          <CheckCircle2 size={15} color="#10b981" />
                          <span>
                            Verified Evidence ({msg.response.evidence.length} commit
                            {msg.response.evidence.length > 1 ? 's' : ''}):
                          </span>
                        </div>

                        <div className="ask-evidence-cards">
                          {msg.response.evidence.map((ev) => (
                            <div key={ev.commit_id} className="ask-evidence-card">
                              <div className="ask-evidence-left">
                                <button
                                  type="button"
                                  className="ask-commit-pill"
                                  onClick={() => openCommitDiff(ev.commit_id, ev.parent_id)}
                                  title="Click to view diff in Diff Inspector"
                                >
                                  <span>#{ev.commit_id}</span>
                                  <ExternalLink size={11} />
                                </button>

                                <span className="ask-evidence-msg">&ldquo;{ev.message}&rdquo;</span>

                                <span className="ask-evidence-meta">
                                  by <strong>{ev.author}</strong> on {ev.timestamp.slice(0, 10)}
                                </span>
                              </div>

                              <div className="ask-evidence-stats">
                                {ev.row_changes_summary.inserts > 0 && (
                                  <span className="ask-stat-badge ins">+{ev.row_changes_summary.inserts}</span>
                                )}
                                {ev.row_changes_summary.updates > 0 && (
                                  <span className="ask-stat-badge upd">~{ev.row_changes_summary.updates}</span>
                                )}
                                {ev.row_changes_summary.deletes > 0 && (
                                  <span className="ask-stat-badge del">-{ev.row_changes_summary.deletes}</span>
                                )}
                                {ev.schema_changes.length > 0 && (
                                  <span
                                    className="ask-stat-badge ddl"
                                    title={ev.schema_changes.map((s) => `${s.operation} ${s.table}`).join(', ')}
                                  >
                                    DDL ({ev.schema_changes.length})
                                  </span>
                                )}

                                <button
                                  type="button"
                                  className="btn btn-secondary btn-sm"
                                  style={{ padding: '3px 8px', fontSize: '0.6875rem' }}
                                  onClick={() => openCommitDiff(ev.commit_id, ev.parent_id)}
                                >
                                  Inspect Diff
                                </button>
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* Historical Coverage Note */}
                    {msg.response.coverage_note && (
                      <div className="ask-coverage-box">
                        <Info size={14} color="#3b82f6" />
                        <span>{msg.response.coverage_note}</span>
                      </div>
                    )}
                  </div>
                ) : null}
              </div>
            ))}

            {isAskingAssistant && (
              <div className="ask-loading-bubble">
                <Sparkles size={14} className="spin" color="#6366f1" />
                <span>Analyzing repository evidence and report totals...</span>
              </div>
            )}
            <div ref={messagesEndRef} />
          </div>

          {/* Input Footer */}
          <form
            className="ask-drawer-footer"
            onSubmit={(e) => {
              e.preventDefault();
              askAssistant();
            }}
          >
            <div className="ask-input-wrapper">
              <div className="ask-input-box">
                <Search size={15} className="ask-input-icon" />
                <input
                  ref={inputRef}
                  type="text"
                  value={assistantDraft}
                  onChange={(e) => setAssistantDraft(e.target.value)}
                  placeholder="Ask DataGit about commits, rows, or schema..."
                  disabled={isAskingAssistant}
                />
              </div>
              <button
                type="submit"
                className="btn btn-primary btn-sm"
                disabled={isAskingAssistant || !assistantDraft.trim()}
                style={{ display: 'inline-flex', alignItems: 'center', gap: '5px', whiteSpace: 'nowrap' }}
              >
                <Sparkles size={14} className={isAskingAssistant ? 'spin' : ''} />
                <span>{isAskingAssistant ? 'Analyzing...' : 'Ask'}</span>
              </button>
            </div>
          </form>
        </aside>
      )}
    </div>
  );
};
