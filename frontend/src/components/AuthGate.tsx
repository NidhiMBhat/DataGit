import React, { FormEvent, useCallback, useEffect, useState } from 'react';
import { apiRequest, ApiError } from '../services/api';
import { useApp } from '../context/AppContext';

interface Workspace {
  workspace_id: string;
  workspace_name: string;
  organization_id: string | null;
  organization_name: string;
  workspace_type: 'individual' | 'organization';
  role: 'owner' | 'viewer' | 'editor';
  is_organization_owner: boolean;
}

interface AuthSession {
  user: { user_id: string; email: string; username: string };
  workspaces: Workspace[];
  active_workspace: Workspace | null;
  role: 'owner' | 'viewer' | 'editor' | null;
}

interface Member {
  user_id: string;
  email: string;
  username: string;
  role: 'owner' | 'viewer' | 'editor';
  is_organization_owner: boolean;
}

const errorMessage = (error: unknown) =>
  error instanceof Error ? error.message : 'Something went wrong.';

export const AuthGate: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { refreshState } = useApp();
  const [session, setSession] = useState<AuthSession | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [creatingProject, setCreatingProject] = useState(false);
  const search = new URLSearchParams(window.location.search);
  const invitationToken = search.get('token') || search.get('invite') || '';

  const loadSession = useCallback(async () => {
    try {
      const current = await apiRequest<AuthSession>('/auth/session');
      setSession(current);
      setError('');
      await refreshState();
    } catch (requestError) {
      setSession(null);
      if (!(requestError instanceof ApiError) || requestError.status !== 401) {
        setError(errorMessage(requestError));
      }
    } finally {
      setLoading(false);
    }
  }, [refreshState]);

  useEffect(() => {
    void loadSession();
  }, [loadSession]);

  const completeAuth = async (endpoint: string, body: Record<string, unknown>) => {
    await apiRequest(endpoint, { method: 'POST', body });
    if (endpoint === '/invites/accept') {
      const url = new URL(window.location.href);
      url.searchParams.delete('invite');
      url.searchParams.delete('token');
      window.history.replaceState({}, '', url);
    }
    await loadSession();
  };

  const chooseWorkspace = async (workspaceId: string) => {
    try {
      await apiRequest(`/auth/select-workspace?workspace_id=${encodeURIComponent(workspaceId)}`, {
        method: 'POST',
      });
      await loadSession();
    } catch (requestError) {
      setError(errorMessage(requestError));
    }
  };

  const signOut = async () => {
    try {
      await apiRequest('/auth/logout', { method: 'POST' });
      setError('');
    } catch (requestError) {
      setError(errorMessage(requestError));
    } finally {
      setSession(null);
    }
  };

  if (loading) {
    return <div className="auth-loading">Loading DataGit...</div>;
  }

  if (!session) {
    return (
      <AuthEntry
        invitationToken={invitationToken}
        error={error}
        onError={setError}
        onComplete={completeAuth}
      />
    );
  }

  const active = session.active_workspace;
  return (
    <>
      <div className="workspace-toolbar">
        <div className="workspace-toolbar-identity">
          <strong>{session.user.username}</strong>
          <span>{active ? `${active.organization_name} / ${active.workspace_name}` : 'No project selected'}</span>
          {active && <span className="workspace-role">{active.role}</span>}
        </div>
        <div className="workspace-toolbar-actions">
          {session.workspaces.length > 1 && (
            <select
              className="form-select workspace-selector"
              value={active?.workspace_id || ''}
              onChange={(event) => void chooseWorkspace(event.target.value)}
              aria-label="Select project"
            >
              {session.workspaces.map((workspace) => (
                <option key={workspace.workspace_id} value={workspace.workspace_id}>
                  {workspace.organization_name} / {workspace.workspace_name}
                </option>
              ))}
            </select>
          )}
          {active?.workspace_type === 'organization' && active.role !== 'viewer' && (
            <button className="auth-secondary-button" onClick={() => setCreatingProject(true)}>New project</button>
          )}
          {active?.workspace_type === 'organization' && active.is_organization_owner && (
            <WorkspaceManagement workspace={active} onError={setError} onRefresh={loadSession} />
          )}
          {creatingProject && (
            <WorkspaceCreateDialog
              onClose={() => setCreatingProject(false)}
              onError={setError}
              onRefresh={loadSession}
            />
          )}
          <button className="auth-secondary-button" onClick={() => void signOut()}>Sign out</button>
        </div>
      </div>
      {!active ? (
        <ProjectSetup session={session} onError={setError} onRefresh={loadSession} />
      ) : (
        children
      )}
      {error && <div className="auth-toast" role="alert">{error}</div>}
      {invitationToken && (
        <AcceptInvitation token={invitationToken} onError={setError} onRefresh={loadSession} />
      )}
    </>
  );
};

interface EntryProps {
  invitationToken: string;
  error: string;
  onError: (message: string) => void;
  onComplete: (endpoint: string, body: Record<string, unknown>) => Promise<void>;
}

const AuthEntry: React.FC<EntryProps> = ({ invitationToken, error, onError, onComplete }) => {
  const [mode, setMode] = useState<'login' | 'individual' | 'organization' | 'invitation'>(
    invitationToken ? 'invitation' : 'login',
  );
  const [submitting, setSubmitting] = useState(false);
  const [inviteDetails, setInviteDetails] = useState<{
    workspace_name: string;
    inviter_name: string;
    invited_email: string;
    role: string;
    account_exists: boolean;
  } | null>(null);

  useEffect(() => {
    if (mode !== 'invitation' || !invitationToken) return;
    apiRequest<typeof inviteDetails>(`/invites/${encodeURIComponent(invitationToken)}`)
      .then(setInviteDetails)
      .catch((requestError: unknown) => onError(errorMessage(requestError)));
  }, [invitationToken, mode, onError]);

  const submit = async (
    event: FormEvent<HTMLFormElement>,
    endpoint: string,
    body: Record<string, unknown>,
  ) => {
    event.preventDefault();
    setSubmitting(true);
    onError('');
    try {
      await onComplete(endpoint, body);
    } catch (requestError) {
      onError(errorMessage(requestError));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="auth-page">
      <section className="auth-card">
        <div className="auth-brand"><span>DG</span><strong>DataGit</strong></div>
        <p className="auth-eyebrow">DATABASE VERSION CONTROL</p>
        <h1>{mode === 'login' ? 'Welcome back' : mode === 'organization' ? 'Create your organization' : mode === 'individual' ? 'Create your account' : 'Join your team'}</h1>
        <p className="auth-description">
          {mode === 'login'
            ? 'Sign in to open your organization’s database projects.'
            : mode === 'organization'
              ? 'Set up your organization and its first workspace.'
              : mode === 'individual'
                ? 'Create a personal workspace and start using DataGit.'
                : 'Accept your organization’s invitation to create an account or join an existing one.'}
        </p>
        <div className="auth-tabs" role="tablist">
          <button className={mode === 'login' ? 'selected' : ''} onClick={() => setMode('login')}>Sign in</button>
          <button className={mode === 'individual' ? 'selected' : ''} onClick={() => setMode('individual')}>Individual</button>
          <button className={mode === 'organization' ? 'selected' : ''} onClick={() => setMode('organization')}>Create organization</button>
        </div>

        {mode === 'login' && (
          <form className="auth-form" onSubmit={(event) => {
            const form = new FormData(event.currentTarget);
            void submit(event, '/auth/login', {
              email: form.get('email'),
              password: form.get('password'),
            });
          }}>
            <label>Email<input name="email" type="email" autoComplete="email" required /></label>
            <label>Password<input name="password" type="password" autoComplete="current-password" required /></label>
            <button className="auth-primary-button" disabled={submitting}>
              {submitting ? 'Signing in...' : 'Sign in'}
            </button>
          </form>
        )}

        {mode === 'organization' && (
          <form className="auth-form auth-form-scroll" onSubmit={(event) => {
            const form = new FormData(event.currentTarget);
            const useCustomDatabase = form.get('use_custom_db') === 'on';
            void submit(event, '/auth/register', {
              account_type: 'organization',
              organization_name: form.get('organization_name'),
              full_name: form.get('username'),
              email: form.get('email'),
              password: form.get('password'),
              use_default_db: !useCustomDatabase,
              db_config: useCustomDatabase ? {
                host: form.get('database_host'),
                port: Number(form.get('database_port')),
                dbname: form.get('database_name'),
                user: form.get('database_username'),
                password: form.get('database_password'),
                sslmode: form.get('database_sslmode'),
              } : null,
            });
          }}>
            <label>Organization name<input name="organization_name" required maxLength={160} /></label>
            <label>Administrator name<input name="username" required maxLength={100} autoComplete="name" /></label>
            <label>Work email<input name="email" type="email" required autoComplete="email" /></label>
            <label>Password (at least 6 characters)<input name="password" type="password" required minLength={6} autoComplete="new-password" /></label>
            <label className="auth-checkbox-label"><input type="checkbox" name="use_custom_db" /> Configure a custom PostgreSQL database</label>
            <fieldset>
              <legend>Workspace PostgreSQL connection (optional)</legend>
              <label>Host<input name="database_host" placeholder="localhost or database host" /></label>
              <div className="auth-field-row">
                <label>Port<input name="database_port" type="number" defaultValue={5432} min={1} max={65535} /></label>
                <label>SSL mode<select name="database_sslmode" defaultValue="prefer"><option>prefer</option><option>require</option><option>verify-full</option><option>disable</option></select></label>
              </div>
              <label>Database name<input name="database_name" /></label>
              <label>Database username<input name="database_username" autoComplete="username" /></label>
              <label>Database password<input name="database_password" type="password" autoComplete="new-password" /></label>
            </fieldset>
            <p className="auth-note">Without a custom connection, the workspace uses the server’s DB_* environment settings. Custom credentials are encrypted; use a database separate from DataGit’s control database.</p>
            <button className="auth-primary-button" disabled={submitting}>
              {submitting ? 'Creating organization...' : 'Create organization'}
            </button>
          </form>
        )}

        {mode === 'individual' && (
          <form className="auth-form auth-form-scroll" onSubmit={(event) => {
            const form = new FormData(event.currentTarget);
            const useCustomDatabase = form.get('use_custom_db') === 'on';
            void submit(event, '/auth/register', {
              account_type: 'individual',
              full_name: form.get('full_name'),
              email: form.get('email'),
              password: form.get('password'),
              use_default_db: !useCustomDatabase,
              db_config: useCustomDatabase ? {
                host: form.get('database_host'),
                port: Number(form.get('database_port')),
                dbname: form.get('database_name'),
                user: form.get('database_username'),
                password: form.get('database_password'),
                sslmode: form.get('database_sslmode'),
              } : null,
            });
          }}>
            <label>Full name<input name="full_name" required maxLength={160} autoComplete="name" /></label>
            <label>Email<input name="email" type="email" required autoComplete="email" /></label>
            <label>Password (at least 6 characters)<input name="password" type="password" required minLength={6} autoComplete="new-password" /></label>
            <label className="auth-checkbox-label"><input type="checkbox" name="use_custom_db" /> Configure a custom PostgreSQL database</label>
            <fieldset>
              <legend>Workspace PostgreSQL connection (optional)</legend>
              <label>Host<input name="database_host" placeholder="localhost or database host" /></label>
              <div className="auth-field-row">
                <label>Port<input name="database_port" type="number" defaultValue={5432} min={1} max={65535} /></label>
                <label>SSL mode<select name="database_sslmode" defaultValue="prefer"><option>prefer</option><option>require</option><option>verify-full</option><option>disable</option></select></label>
              </div>
              <label>Database name<input name="database_name" /></label>
              <label>Database username<input name="database_username" /></label>
              <label>Database password<input name="database_password" type="password" autoComplete="new-password" /></label>
            </fieldset>
            <p className="auth-note">Without a custom connection, your workspace uses the server’s DB_* environment settings.</p>
            <button className="auth-primary-button" disabled={submitting}>
              {submitting ? 'Creating account...' : 'Create individual account'}
            </button>
          </form>
        )}

        {mode === 'invitation' && (
          <form className="auth-form" onSubmit={(event) => {
            const form = new FormData(event.currentTarget);
            void submit(event, '/invites/accept', {
              token: invitationToken,
              full_name: form.get('username'),
              password: form.get('password'),
            });
          }}>
            {inviteDetails && (
              <div className="auth-invite-summary">
                <strong>{inviteDetails.workspace_name}</strong>
                <span>Invited by {inviteDetails.inviter_name} as {inviteDetails.role}</span>
                <span>{inviteDetails.invited_email}</span>
                {inviteDetails.account_exists && <span>Use your existing DataGit password.</span>}
              </div>
            )}
            <label>Your name (for new accounts)<input name="username" autoComplete="name" /></label>
            <label>Password<input name="password" type="password" required minLength={6} autoComplete="current-password" /></label>
            <button className="auth-primary-button" disabled={submitting}>
              {submitting ? 'Accepting invitation...' : 'Accept invitation'}
            </button>
            <p className="auth-note">Use the invited email’s existing password if you already have a DataGit account.</p>
          </form>
        )}
        {error && <p className="auth-error" role="alert">{error}</p>}
      </section>
    </main>
  );
};

const ProjectSetup: React.FC<{
  session: AuthSession;
  onError: (message: string) => void;
  onRefresh: () => Promise<void>;
}> = ({ session, onError, onRefresh }) => {
  if (!session.workspaces[0]?.is_organization_owner) {
    return <div className="project-empty">Your account has no project assigned. Ask your organization administrator for an invitation.</div>;
  }
  return (
    <section className="project-setup">
      <h2>Create a database project</h2>
      <DatabaseConnectionForm
        submitLabel="Create project"
        onSubmit={async (values) => {
          try {
            const project = await apiRequest<{ workspace_id: string }>('/workspaces', {
              method: 'POST',
              body: values,
            });
            await apiRequest(`/auth/select-workspace?workspace_id=${encodeURIComponent(project.workspace_id)}`, {
              method: 'POST',
            });
            await onRefresh();
          } catch (requestError) {
            onError(errorMessage(requestError));
          }
        }}
      />
    </section>
  );
};

const WorkspaceCreateDialog: React.FC<{
  onClose: () => void;
  onError: (message: string) => void;
  onRefresh: () => Promise<void>;
}> = ({ onClose, onError, onRefresh }) => (
  <div className="auth-overlay" role="presentation" onMouseDown={(event) => {
    if (event.target === event.currentTarget) onClose();
  }}>
    <section className="auth-management-card" role="dialog" aria-modal="true" aria-label="Create database project">
      <div className="auth-management-heading">
        <div><p className="auth-eyebrow">ORGANIZATION ADMIN</p><h2>Create a database project</h2></div>
        <button className="auth-secondary-button" onClick={onClose}>Close</button>
      </div>
      <DatabaseConnectionForm
        includeName
        submitLabel="Create project"
        onSubmit={async (values) => {
          try {
            const project = await apiRequest<{ workspace_id: string }>('/workspaces', {
              method: 'POST',
              body: values,
            });
            await apiRequest(`/auth/select-workspace?workspace_id=${encodeURIComponent(project.workspace_id)}`, {
              method: 'POST',
            });
            onClose();
            await onRefresh();
          } catch (requestError) {
            onError(errorMessage(requestError));
          }
        }}
      />
    </section>
  </div>
);

const DatabaseConnectionForm: React.FC<{
  submitLabel: string;
  includeName?: boolean;
  onSubmit: (values: Record<string, unknown>) => Promise<void>;
}> = ({ submitLabel, includeName = false, onSubmit }) => (
  <form className="auth-form project-connection-form" onSubmit={(event) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    void onSubmit({
      ...(includeName ? { name: form.get('name') } : {}),
      database_host: form.get('database_host'),
      database_port: Number(form.get('database_port')),
      database_name: form.get('database_name'),
      database_username: form.get('database_username'),
      database_password: form.get('database_password'),
      database_sslmode: form.get('database_sslmode'),
    });
  }}>
    {includeName && <label>Project name<input name="name" required /></label>}
    <label>Database host<input name="database_host" placeholder="localhost or database host" required /></label>
    <div className="auth-field-row">
      <label>Port<input name="database_port" type="number" defaultValue={5432} min={1} max={65535} required /></label>
      <label>SSL mode<select name="database_sslmode" defaultValue="prefer"><option>prefer</option><option>require</option><option>verify-full</option><option>disable</option></select></label>
    </div>
    <label>Database name<input name="database_name" required /></label>
    <label>Database username<input name="database_username" required /></label>
    <label>Database password<input name="database_password" type="password" required autoComplete="new-password" /></label>
    <button className="auth-primary-button"> {submitLabel} </button>
  </form>
);

const WorkspaceManagement: React.FC<{
  workspace: Workspace;
  onError: (message: string) => void;
  onRefresh: () => Promise<void>;
}> = ({ workspace, onError, onRefresh }) => {
  const [open, setOpen] = useState(false);
  const [members, setMembers] = useState<Member[]>([]);
  const [inviteUrl, setInviteUrl] = useState('');

  const loadMembers = async () => {
    try {
      setMembers(await apiRequest<Member[]>(`/workspaces/${workspace.workspace_id}/members`));
    } catch (requestError) {
      onError(errorMessage(requestError));
    }
  };

  useEffect(() => {
    if (open) void loadMembers();
  }, [open, workspace.workspace_id]);

  const createInvite = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    try {
      const invitation = await apiRequest<{ token: string; invite_link?: string }>(
        `/workspaces/${workspace.workspace_id}/invitations`,
        { method: 'POST', body: { email: form.get('email'), role: form.get('role') } },
      );
      const url = invitation.invite_link
        ? invitation.invite_link
        : (() => {
          const inviteUrl = new URL(window.location.href);
          inviteUrl.searchParams.set('token', invitation.token);
          return inviteUrl.toString();
        })();
      setInviteUrl(url);
      formElement.reset();
    } catch (requestError) {
      onError(errorMessage(requestError));
    }
  };

  const changeRole = async (member: Member, role: string) => {
    try {
      await apiRequest(`/workspaces/${workspace.workspace_id}/members/${member.user_id}`, {
        method: 'PUT',
        body: { role },
      });
      await loadMembers();
      await onRefresh();
    } catch (requestError) {
      onError(errorMessage(requestError));
    }
  };

  return (
    <>
      <button className="auth-secondary-button" onClick={() => setOpen(true)}>Manage team</button>
      {open && (
        <div className="auth-overlay" role="presentation" onMouseDown={(event) => {
          if (event.target === event.currentTarget) setOpen(false);
        }}>
          <section className="auth-management-card" role="dialog" aria-modal="true" aria-label="Manage collaborators">
            <div className="auth-management-heading">
              <div><p className="auth-eyebrow">ORGANIZATION ADMIN</p><h2>Project collaborators</h2></div>
              <button className="auth-secondary-button" onClick={() => setOpen(false)}>Close</button>
            </div>
            <form className="auth-invite-form" onSubmit={(event) => void createInvite(event)}>
              <label>Email<input name="email" type="email" required /></label>
              <label>Access<select name="role" defaultValue="editor"><option value="editor">Editor</option><option value="viewer">Viewer</option></select></label>
              <button className="auth-primary-button">Create invite link</button>
            </form>
            {inviteUrl && <div className="auth-invite-link"><strong>Copy this single-use invite link:</strong><input readOnly value={inviteUrl} onFocus={(event) => event.currentTarget.select()} /></div>}
            <div className="auth-member-list">
              {members.map((member) => (
                <div className="auth-member" key={member.user_id}>
                  <span><strong>{member.username}</strong><small>{member.email}</small></span>
                  {member.is_organization_owner ? <span className="workspace-role">Admin</span> : (
                    <select
                      aria-label={`Role for ${member.username}`}
                      value={member.role}
                      disabled={workspace.role !== 'owner'}
                      onChange={(event) => void changeRole(member, event.target.value)}
                    >
                      <option value="viewer">Viewer</option><option value="editor">Editor</option>
                    </select>
                  )}
                </div>
              ))}
            </div>
          </section>
        </div>
      )}
    </>
  );
};

const AcceptInvitation: React.FC<{
  token: string;
  onError: (message: string) => void;
  onRefresh: () => Promise<void>;
}> = ({ token, onError, onRefresh }) => {
  const [accepted, setAccepted] = useState(false);
  if (accepted) return null;
  return (
    <div className="invitation-banner">
      <span>You are signed in. Accept your pending project invitation.</span>
      <button className="auth-primary-button" onClick={async () => {
        try {
          await apiRequest('/auth/invitations/accept', { method: 'POST', body: { token } });
          setAccepted(true);
          await onRefresh();
          const url = new URL(window.location.href);
          url.searchParams.delete('invite');
          url.searchParams.delete('token');
          window.history.replaceState({}, '', url);
        } catch (requestError) {
          onError(errorMessage(requestError));
        }
      }}>Accept invitation</button>
    </div>
  );
};
