import React, { useEffect, useMemo, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ArrowUpRight, BriefcaseBusiness, Check, CircleDollarSign,
  LayoutDashboard, LogOut, MapPin, MoreHorizontal, Play, RefreshCw, Search,
  Settings2, SlidersHorizontal, Sparkles, Target,
} from 'lucide-react'
import './styles.css'

const API_URL = (
  import.meta.env.VITE_API_URL ||
  (import.meta.env.DEV ? 'http://localhost:8000' : '')
).replace(/\/$/, '')

function Avatar({ name }) {
  const initials = name?.split(' ').map((part) => part[0]).join('').slice(0, 2) || 'FA'
  return <div className="avatar" title={name}>{initials}</div>
}

function StatCard({ icon: Icon, label, value, detail, accent }) {
  return (
    <article className="stat-card">
      <div className={`stat-icon ${accent}`}><Icon size={18} strokeWidth={1.8} /></div>
      <div>
        <p>{label}</p>
        <strong>{value}</strong>
        {detail && <span>{detail}</span>}
      </div>
    </article>
  )
}

function Score({ value }) {
  const score = Number(value || 0)
  const tone = score >= 7 ? 'strong' : score >= 5 ? 'fair' : 'low'
  return <div className={`score ${tone}`}><strong>{score.toFixed(0)}</strong><span>/10</span></div>
}

function App() {
  const [dashboard, setDashboard] = useState(null)
  const [authenticated, setAuthenticated] = useState(false)
  const [authMode, setAuthMode] = useState(() => (
    new URLSearchParams(window.location.search).has('token') ? 'reset' : 'login'
  ))
  const [resetToken, setResetToken] = useState(() => (
    new URLSearchParams(window.location.search).get('token') || ''
  ))
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [authError, setAuthError] = useState('')
  const [authMessage, setAuthMessage] = useState('')
  const [loading, setLoading] = useState(true)
  const [running, setRunning] = useState(false)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('All')
  const [runMessage, setRunMessage] = useState('')
  const [runOutput, setRunOutput] = useState('')
  const [activeTab, setActiveTab] = useState('Overview')
  const [filterOpen, setFilterOpen] = useState(false)
  const [minimumScore, setMinimumScore] = useState(0)
  const [locationFilter, setLocationFilter] = useState('All locations')
  const [profileMenuOpen, setProfileMenuOpen] = useState(false)
  const [profileForm, setProfileForm] = useState({
    name: '',
    current_title: '',
    core_skills: '',
    target_titles: '',
    target_locations: '',
  })
  const [profileMessage, setProfileMessage] = useState('')
  const [profileSaving, setProfileSaving] = useState(false)
  const [emailOnRun, setEmailOnRun] = useState(false)

  const load = async () => {
    setLoading(true)
    try {
      const response = await fetch(`${API_URL}/api/dashboard`, { credentials: 'include' })
      if (response.status === 401) {
        setAuthenticated(false)
        setDashboard(null)
        return
      }
      if (!response.ok) throw new Error('API unavailable')
      setDashboard(await response.json())
      setAuthError('')
    } catch {
      setAuthError('Could not connect to the backend.')
    } finally {
      setLoading(false)
    }
  }

  const checkSession = async () => {
    setLoading(true)
    try {
      const response = await fetch(`${API_URL}/api/auth/status`, { credentials: 'include' })
      if (!response.ok) throw new Error('Could not check login status')
      const data = await response.json()
      setAuthenticated(data.authenticated === true)
      if (data.authenticated === true) {
        await load()
      } else {
        setDashboard(null)
      }
    } catch {
      setAuthError('Could not connect to the backend.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { checkSession() }, [])

  useEffect(() => {
    if (!dashboard?.profile) return
    setProfileForm({
      name: dashboard.profile.name || '',
      current_title: dashboard.profile.current_title || '',
      core_skills: (dashboard.profile.core_skills || []).join(', '),
      target_titles: (dashboard.profile.target_titles || []).join(', '),
      target_locations: (dashboard.profile.target_locations || []).join(', '),
    })
  }, [dashboard?.profile])

  const authenticate = async (event) => {
    event.preventDefault()
    setAuthError('')
    setAuthMessage('')
    try {
      if (authMode === 'forgot') {
        const response = await fetch(`${API_URL}/api/auth/forgot-password`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email }),
        })
        const data = await response.json().catch(() => ({}))
        if (!response.ok) {
          setAuthError(data.detail || 'Could not request a password reset. Try again.')
          return
        }
        setAuthMessage(data.message)
        return
      }
      if (authMode === 'reset') {
        const response = await fetch(`${API_URL}/api/auth/reset-password`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ token: resetToken, password }),
        })
        const data = await response.json().catch(() => ({}))
        if (!response.ok) {
          setAuthError(data.detail || 'Could not reset your password. Request a new link.')
          return
        }
        setPassword('')
        setResetToken('')
        setAuthMode('login')
        setAuthMessage(data.message)
        window.history.replaceState({}, '', window.location.pathname)
        return
      }
      const registering = authMode === 'register'
      const response = await fetch(`${API_URL}/api/auth/${registering ? 'register' : 'login'}`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password }),
      })
      if (!response.ok) {
        const error = await response.json().catch(() => ({}))
        setAuthError((typeof error.detail === 'string' && error.detail) || (response.status === 503
          ? 'Account service is unavailable. Check the database configuration.'
          : 'Could not authenticate. Check your details and try again.'))
        return
      }
      setPassword('')
      setAuthMessage('')
      setAuthenticated(true)
      await load()
    } catch {
      setAuthError('Could not connect to the backend.')
    }
  }

  const signOut = async () => {
    try {
      const response = await fetch(`${API_URL}/api/auth/logout`, { method: 'POST', credentials: 'include' })
      if (!response.ok) throw new Error('Could not sign out. Please try again.')
      setAuthenticated(false)
      setDashboard(null)
      setAuthError('')
    } catch (error) {
      setAuthError(error.message || 'Could not sign out. Please try again.')
    }
  }

  const saveProfile = async (event) => {
    event.preventDefault()
    setProfileSaving(true)
    setProfileMessage('')
    try {
      const response = await fetch(`${API_URL}/api/profile`, {
        method: 'PUT',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: profileForm.name,
          current_title: profileForm.current_title,
          core_skills: profileForm.core_skills.split(',').map((item) => item.trim()).filter(Boolean),
          target_titles: profileForm.target_titles.split(',').map((item) => item.trim()).filter(Boolean),
          target_locations: profileForm.target_locations.split(',').map((item) => item.trim()).filter(Boolean),
        }),
      })
      const data = await response.json()
      if (!response.ok) throw new Error(data.detail || 'Could not save your profile.')
      setDashboard((current) => ({ ...current, profile: data }))
      setProfileMessage('Search profile saved.')
    } catch (error) {
      setProfileMessage(error.message || 'Could not save your profile.')
    } finally {
      setProfileSaving(false)
    }
  }

  const runAgent = async () => {
    setRunning(true)
    setRunMessage('')
    setRunOutput('')
    try {
      const response = await fetch(`${API_URL}/api/run`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode: 'live', limit: 10, no_draft: false, send_email: emailOnRun }),
      })
      const data = await response.json()
      if (response.status === 401) {
        setAuthenticated(false)
        setDashboard(null)
        setRunMessage('Your session expired. Sign in again to run a search.')
        return
      }
      if (!response.ok) {
        setRunMessage(data.detail || `Search request failed (${response.status}).`)
        return
      }
      const output = String(data.output || '')
      const noMatches = output.includes('nothing new today.') || output.includes('nothing cleared the threshold')
      setRunOutput(output)
      if (output.includes('! email failed')) {
        setRunMessage('Search finished, but email delivery failed. Check the run details.')
      } else if (!data.ok) {
        setRunMessage('Search failed. Check the run details.')
      } else if (emailOnRun && output.includes('mailed ->')) {
        setRunMessage(noMatches
          ? 'No matching jobs found; an empty digest was sent to your account email.'
          : 'Search finished and the digest email was sent.')
      } else if (emailOnRun) {
        setRunMessage('Search finished, but no email confirmation was returned. Check the run details.')
      } else if (noMatches) {
        setRunMessage('No matching jobs found. Try broader role or location preferences.')
      } else {
        setRunMessage('Search finished.')
      }
      await load()
    } catch {
      setRunMessage('Backend is unavailable. Start the API or check VITE_API_URL.')
    } finally {
      setRunning(false)
    }
  }

  const toggleApplied = async (job) => {
    try {
      const response = await fetch(`${API_URL}/api/jobs/${encodeURIComponent(job.job_id)}`, {
        method: 'PATCH',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ applied: !job.applied }),
      })
      if (response.ok) await load()
    } catch {
      setDashboard((current) => ({
        ...current,
        jobs: current.jobs.map((item) => item.job_id === job.job_id ? { ...item, applied: !item.applied } : item),
      }))
    }
  }

  const jobs = dashboard?.jobs || []
  const filteredJobs = useMemo(() => jobs.filter((job) => {
    const matchesQuery = `${job.title} ${job.company} ${job.location}`.toLowerCase().includes(query.toLowerCase())
    const matchesScore = Number(job.score || 0) >= minimumScore
    const matchesLocation =
      locationFilter === 'All locations' ||
      String(job.location || '').toLowerCase().includes(locationFilter.toLowerCase())
    const matchesFilter =
      filter === 'All' ||
      (filter === 'Strong matches' && Number(job.score) >= 7) ||
      (filter === 'Applied' && job.applied)
    return matchesQuery && matchesScore && matchesLocation && matchesFilter
  }), [jobs, query, filter, minimumScore, locationFilter])

  const profile = dashboard?.profile || {
    name: 'Job Search Profile',
    current_title: 'Profile unavailable',
    core_skills: [],
    target_titles: [],
  }
  const stats = dashboard?.stats || {}

  if (!authenticated) {
    const registering = authMode === 'register'
    const recovering = authMode === 'forgot'
    const resetting = authMode === 'reset'
    return (
      <main className="login-page">
        <form className="login-card" onSubmit={authenticate}>
          <div className="brand-mark login-mark"><Target size={22} /></div>
          <p className="eyebrow">PERSONAL WORKSPACE</p>
          <h1>
            {registering ? 'Create your account' : recovering ? 'Reset your password'
              : resetting ? 'Choose a new password' : 'Sign in to Job Hunt'}
          </h1>
          <p>
            {registering ? 'Create an account to start your private job search.'
              : recovering ? "Enter your account email and we'll send a reset link if it's registered."
                : resetting ? 'Choose a new password for your account.'
                  : 'Sign in to continue to your job search.'}
          </p>
          {!resetting && (
            <label>
              Email
              <input type="email" value={email} onChange={(event) => setEmail(event.target.value)} autoComplete="email" maxLength="254" required />
            </label>
          )}
          {!recovering && (
            <label>
              Password
              <input type="password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete={registering || resetting ? 'new-password' : 'current-password'} minLength="12" maxLength="128" required />
            </label>
          )}
          {authError && <div className="login-error">{authError}</div>}
          {authMessage && <div className="login-success">{authMessage}</div>}
          <button className="primary-button login-button" type="submit">
            {registering ? 'Create account' : recovering ? 'Send reset link'
              : resetting ? 'Update password' : 'Sign in'}
          </button>
          {!resetting && (
            <button className="auth-mode-button" type="button" onClick={() => {
              setAuthMode(recovering ? 'login' : registering ? 'login' : 'register')
              setAuthError('')
              setAuthMessage('')
            }}>
              {recovering ? 'Back to sign in' : registering ? 'Already have an account? Sign in' : 'New here? Create an account'}
            </button>
          )}
          {authMode === 'login' && (
            <button className="auth-mode-button" type="button" onClick={() => {
              setAuthMode('forgot')
              setAuthError('')
              setAuthMessage('')
            }}>
              Forgot password?
            </button>
          )}
          {resetting && (
            <button className="auth-mode-button" type="button" onClick={() => {
              setAuthMode('forgot')
              setResetToken('')
              setAuthError('')
            }}>
              Request a new reset link
            </button>
          )}
        </form>
      </main>
    )
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark"><Target size={20} strokeWidth={2.1} /></div>
          <span>Job Hunt</span>
        </div>
        <nav>
          <button className={`nav-item ${activeTab === 'Overview' ? 'active' : ''}`} onClick={() => setActiveTab('Overview')}><LayoutDashboard size={18} />Overview</button>
          <button className={`nav-item ${activeTab === 'Opportunities' ? 'active' : ''}`} onClick={() => setActiveTab('Opportunities')}><BriefcaseBusiness size={18} />Opportunities<span className="nav-count">{jobs.length}</span></button>
          <button className={`nav-item ${activeTab === 'Application kit' ? 'active' : ''}`} onClick={() => setActiveTab('Application kit')}><CircleDollarSign size={18} />Application kit</button>
          <button className={`nav-item ${activeTab === 'Preferences' ? 'active' : ''}`} onClick={() => setActiveTab('Preferences')}><Settings2 size={18} />Preferences</button>
        </nav>
        <div className="sidebar-bottom">
          <div className="profile-mini">
            <Avatar name={profile.name} />
            <div><strong>{profile.name}</strong><span>{profile.current_title}</span></div>
            <MoreHorizontal size={18} />
          </div>
        </div>
      </aside>

      <main>
        <header className="topbar">
          <div>
            <p className="eyebrow">PERSONAL WORKSPACE</p>
            <h1>Good morning, {profile.name?.split(' ')[0] || 'there'}.</h1>
          </div>
          <div className="header-actions">
            <button className="icon-button" onClick={load} aria-label="Refresh dashboard"><RefreshCw size={17} className={loading ? 'spinning' : ''} /></button>
            <button className="icon-button" onClick={signOut} aria-label="Sign out"><LogOut size={17} /></button>
            <button className="primary-button" onClick={runAgent} disabled={running}>
              {running ? <RefreshCw size={17} className="spinning" /> : <Play size={17} fill="currentColor" />}
              {running ? 'Running search' : 'Run search'}
            </button>
          </div>
        </header>

        {authError && <div className="run-message">{authError}</div>}
        {runMessage && (
          <div className="run-message">
            <strong>{runMessage}</strong>
            {runOutput && <details><summary>Run details</summary><pre>{runOutput}</pre></details>}
          </div>
        )}

        {activeTab === 'Overview' && (
          <>
            <section className="stats-grid">
              <StatCard icon={BriefcaseBusiness} label="Jobs tracked" value={stats.tracked ?? jobs.length} detail="Across all source boards" accent="blue" />
              <StatCard icon={Sparkles} label="Strong matches" value={jobs.filter((job) => Number(job.score) >= 7).length} detail={`Score of ${dashboard?.config?.score_threshold || 7}+`} accent="violet" />
              <StatCard icon={Check} label="Applications" value={stats.applied ?? 0} detail="Marked by you" accent="green" />
              <StatCard icon={Target} label="Source boards" value={stats.boards ?? 15} detail="Greenhouse, Lever & Ashby" accent="amber" />
            </section>
            <section className="content-grid">
              <div className="opportunities">
                <div className="section-heading">
                  <div><p className="eyebrow">DISCOVERED FOR YOU</p><h2>Latest opportunities</h2></div>
                  <button className="filter-button" onClick={() => setFilterOpen((open) => !open)}><SlidersHorizontal size={16} />Filters</button>
                </div>
                {filterOpen && (
                  <div className="advanced-filters">
                    <label>Minimum match
                      <input type="range" min="0" max="10" value={minimumScore} onChange={(event) => setMinimumScore(Number(event.target.value))} />
                      <span>{minimumScore}/10</span>
                    </label>
                    <label>Location
                      <select value={locationFilter} onChange={(event) => setLocationFilter(event.target.value)}>
                        <option>All locations</option>
                        <option>Pune</option>
                        <option>Bengaluru</option>
                        <option>India</option>
                        <option>Remote</option>
                      </select>
                    </label>
                    <button onClick={() => { setMinimumScore(0); setLocationFilter('All locations'); setFilter('All'); setQuery('') }}>Clear filters</button>
                  </div>
                )}
                <div className="toolbar">
                  <label className="search-box"><Search size={17} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search role or company" /></label>
                  <div className="filter-tabs">
                    {['All', 'Strong matches', 'Applied'].map((item) => (
                      <button key={item} className={filter === item ? 'active' : ''} onClick={() => setFilter(item)}>{item}</button>
                    ))}
                  </div>
                </div>
                <div className="job-list">
                  {filteredJobs.slice(0, 6).map((job) => (
                    <article className="job-card" key={job.job_id}>
                      <div className="company-logo">{job.company?.slice(0, 1).toUpperCase()}</div>
                      <div className="job-main">
                        <div className="job-title-row"><div><h3>{job.title}</h3><p>{job.company}<span>•</span><MapPin size={13} />{job.location || 'Location not listed'}</p></div><Score value={job.score} /></div>
                        <p className="job-reason">{job.reason || 'This role has been ranked against your profile.'}</p>
                        <div className="job-actions">
                          <button className={`applied-button ${job.applied ? 'done' : ''}`} onClick={() => toggleApplied(job)}>{job.applied ? <Check size={15} /> : null}{job.applied ? 'Applied' : 'Mark applied'}</button>
                          {job.url && job.url !== '#' && <a href={job.url} target="_blank" rel="noreferrer">View role <ArrowUpRight size={15} /></a>}
                        </div>
                      </div>
                    </article>
                  ))}
                  {filteredJobs.length === 0 && <div className="empty-state"><Search size={22} /><strong>No opportunities found</strong><span>Try another search or filter.</span></div>}
                </div>
              </div>
              <aside className="profile-panel">
                <div className="profile-header">
                  <div><p className="eyebrow">CANDIDATE PROFILE</p><h2>Search profile</h2></div>
                  <div className="menu-anchor">
                    <button className="icon-button" onClick={() => setProfileMenuOpen((open) => !open)} aria-label="Profile menu"><MoreHorizontal size={17} /></button>
                    {profileMenuOpen && <div className="profile-menu"><button onClick={() => setActiveTab('Preferences')}>Edit search profile</button><button onClick={load}>Refresh profile</button></div>}
                  </div>
                </div>
                <div className="profile-person"><Avatar name={profile.name} /><div><strong>{profile.name}</strong><span>{profile.current_title}</span></div></div>
                <div className="profile-section"><span>CORE SKILLS</span><div className="skills">{(profile.core_skills || []).slice(0, 8).map((skill) => <b key={skill}>{skill}</b>)}</div></div>
                <div className="profile-section"><span>TARGET ROLES</span>{(profile.target_titles || []).slice(0, 3).map((title) => <div className="target-role" key={title}><BriefcaseBusiness size={15} /><p>{title}</p></div>)}</div>
                <div className="agent-status"><div className="status-dot" /><div><strong>Agent ready</strong><span>Daily search configured</span></div></div>
              </aside>
            </section>
          </>
        )}

        {activeTab === 'Opportunities' && (
          <section className="workspace-view">
            <div className="section-heading"><div><p className="eyebrow">JOB BOARD</p><h2>All opportunities</h2></div><button className="filter-button" onClick={() => setFilterOpen((open) => !open)}><SlidersHorizontal size={16} />Filters</button></div>
            {filterOpen && <div className="advanced-filters"><label>Minimum match<input type="range" min="0" max="10" value={minimumScore} onChange={(event) => setMinimumScore(Number(event.target.value))} /><span>{minimumScore}/10</span></label><label>Location<select value={locationFilter} onChange={(event) => setLocationFilter(event.target.value)}><option>All locations</option><option>Pune</option><option>Bengaluru</option><option>India</option><option>Remote</option></select></label></div>}
            <div className="toolbar"><label className="search-box"><Search size={17} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search role or company" /></label><div className="filter-tabs">{['All', 'Strong matches', 'Applied'].map((item) => <button key={item} className={filter === item ? 'active' : ''} onClick={() => setFilter(item)}>{item}</button>)}</div></div>
            <div className="job-list">{filteredJobs.map((job) => <article className="job-card" key={job.job_id}><div className="company-logo">{job.company?.slice(0, 1).toUpperCase()}</div><div className="job-main"><div className="job-title-row"><div><h3>{job.title}</h3><p>{job.company}<span>•</span><MapPin size={13} />{job.location}</p></div><Score value={job.score} /></div><p className="job-reason">{job.reason}</p><div className="job-actions"><button className={`applied-button ${job.applied ? 'done' : ''}`} onClick={() => toggleApplied(job)}>{job.applied ? <Check size={15} /> : null}{job.applied ? 'Applied' : 'Mark applied'}</button>{job.url && <a href={job.url} target="_blank" rel="noreferrer">View role <ArrowUpRight size={15} /></a>}</div></div></article>)}</div>
          </section>
        )}

        {activeTab === 'Application kit' && (
          <section className="workspace-view kit-view">
            <div className="section-heading"><div><p className="eyebrow">APPLICATION ASSETS</p><h2>Application kit</h2></div></div>
            <div className="kit-grid">
              <article><span>TAILORED ROLES</span><strong>{jobs.filter((job) => Number(job.score) >= 7).length}</strong><p>Roles with your strongest match score.</p></article>
              <article><span>TRACKED APPLICATIONS</span><strong>{stats.applied ?? 0}</strong><p>Applications marked complete in your tracker.</p></article>
              <article><span>SUGGESTED NEXT STEP</span><strong>{jobs.find((job) => Number(job.score) >= 7)?.company || 'Run search'}</strong><p>Open a strong match, review the role, and prepare its application kit.</p></article>
            </div>
          </section>
        )}

        {activeTab === 'Preferences' && (
          <section className="workspace-view preferences-view">
            <div className="section-heading"><div><p className="eyebrow">WORKSPACE SETTINGS</p><h2>Preferences</h2></div></div>
            <div className="preferences-grid">
              <form className="profile-settings-form" onSubmit={saveProfile}>
                <label>Name<input value={profileForm.name} maxLength="100" required onChange={(event) => setProfileForm({ ...profileForm, name: event.target.value })} /></label>
                <label>Current role or goal<input value={profileForm.current_title} maxLength="160" onChange={(event) => setProfileForm({ ...profileForm, current_title: event.target.value })} placeholder="e.g. Junior Python developer" /></label>
                <label>Core skills, comma-separated<input value={profileForm.core_skills} onChange={(event) => setProfileForm({ ...profileForm, core_skills: event.target.value })} placeholder="Python, Django, PostgreSQL" /></label>
                <label>Target roles, comma-separated<input value={profileForm.target_titles} onChange={(event) => setProfileForm({ ...profileForm, target_titles: event.target.value })} placeholder="Python Developer, Backend Engineer" /></label>
                <label>Target locations, comma-separated<input value={profileForm.target_locations} onChange={(event) => setProfileForm({ ...profileForm, target_locations: event.target.value })} placeholder="Pune, India, Remote" /></label>
                <button className="primary-button" type="submit" disabled={profileSaving}>{profileSaving ? 'Saving' : 'Save search profile'}</button>
                {profileMessage && <span className="profile-message">{profileMessage}</span>}
              </form>
              <label className="email-option">
                <input type="checkbox" checked={emailOnRun} onChange={(event) => setEmailOnRun(event.target.checked)} />
                <span><strong>Send this search digest to my account email</strong><small>Only your account email receives this run’s digest. SMTP must be configured.</small></span>
              </label>
              <div className="preference-row"><div><strong>Minimum match score</strong><span>Filter opportunities below this score.</span></div><div className="preference-control"><input type="range" min="0" max="10" value={minimumScore} onChange={(event) => setMinimumScore(Number(event.target.value))} /><b>{minimumScore}/10</b></div></div>
              <div className="preference-row"><div><strong>Target locations</strong><span>Used as the quick location filter.</span></div><select value={locationFilter} onChange={(event) => setLocationFilter(event.target.value)}><option>All locations</option><option>Pune</option><option>Bengaluru</option><option>India</option><option>Remote</option></select></div>
            </div>
          </section>
        )}

      </main>
    </div>
  )
}

createRoot(document.getElementById('root')).render(<App />)
