import { useEffect, useState } from 'react'
import {
  confirmSignIn,
  fetchAuthSession,
  getCurrentUser,
  signIn,
  signOut,
} from 'aws-amplify/auth'
import {
  ArrowRight,
  Eye,
  EyeOff,
  LoaderCircle,
  LockKeyhole,
  Mail,
  ShieldCheck,
} from 'lucide-react'
import './App.css'
import Dashboard from './components/Dashboard.jsx'

const ROLE_NAMES = {
  hr: 'Human Resources',
  it: 'IT Operations',
  finance: 'Finance',
}

async function loadAuthenticatedUser() {
  const [user, session] = await Promise.all([
    getCurrentUser(),
    fetchAuthSession(),
  ])

  const claims = session.tokens?.idToken?.payload

  if (!claims) {
    throw new Error('Unable to retrieve Cognito ID token.')
  }

  const groups = claims['cognito:groups']
  const normalizedGroups = Array.isArray(groups)
    ? groups.map((group) => String(group).toLowerCase())
    : []

  const role = normalizedGroups.find(
    (group) => Object.hasOwn(ROLE_NAMES, group),
  )

  return {
    username: user.username,
    email: typeof claims.email === 'string' ? claims.email : null,
    userId: user.userId,
    role: role || null,
    groups: normalizedGroups,
  }
}

function App() {
  const [authUser, setAuthUser] = useState(null)
  const [checkingSession, setCheckingSession] = useState(true)

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)

  const [challenge, setChallenge] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true

    async function restoreSession() {
      try {
        const user = await loadAuthenticatedUser()

        if (active) {
          setAuthUser(user)
        }
      } catch {
        // No authenticated session. Keep the login screen visible.
      } finally {
        if (active) {
          setCheckingSession(false)
        }
      }
    }

    restoreSession()

    return () => {
      active = false
    }
  }, [])

  async function handleLogin(event) {
    event.preventDefault()
    setError('')
    setLoading(true)

    try {
      const result = await signIn({
        username: email.trim(),
        password,
      })

      if (
        result.nextStep.signInStep ===
        'CONFIRM_SIGN_IN_WITH_NEW_PASSWORD_REQUIRED'
      ) {
        setChallenge(true)
        setPassword('')
        return
      }

      if (!result.isSignedIn) {
        throw new Error(
          `Additional Cognito verification is required: ${result.nextStep.signInStep}`,
        )
      }

      const user = await loadAuthenticatedUser()
      setAuthUser(user)
      setPassword('')
    } catch (err) {
      console.error('Sign-in failed:', err)
      setError(err.message || 'Unable to sign in. Please try again.')
    } finally {
      setLoading(false)
    }
  }

  async function handleNewPassword(event) {
    event.preventDefault()
    setError('')

    if (newPassword.length < 12) {
      setError('Your new password must contain at least 12 characters.')
      return
    }

    setLoading(true)

    try {
      const result = await confirmSignIn({
        challengeResponse: newPassword,
      })

      if (!result.isSignedIn) {
        throw new Error(
          `Additional verification is required: ${result.nextStep.signInStep}`,
        )
      }

      const user = await loadAuthenticatedUser()
      setAuthUser(user)
      setChallenge(false)
      setNewPassword('')
    } catch (err) {
      console.error('Password confirmation failed:', err)
      setError(err.message || 'Unable to update your password.')
    } finally {
      setLoading(false)
    }
  }

  async function handleLogout() {
    setLoading(true)
    setError('')

    try {
      await signOut()
      setAuthUser(null)
      setEmail('')
      setPassword('')
      setNewPassword('')
      setChallenge(false)
    } catch (err) {
      setError(err.message || 'Unable to sign out.')
    } finally {
      setLoading(false)
    }
  }

  if (checkingSession) {
    return (
      <main className="loading-screen">
        <LoaderCircle className="loading-icon" size={30} />
        <p>Checking your session...</p>
      </main>
    )
  }

  if (authUser) {
    return <Dashboard authUser={authUser} onSignOut={handleLogout} />
  }

  return (
    <main className="login-page">
      <section className="login-introduction">
        <div className="brand brand-light">
          <div className="brand-icon">
            <ShieldCheck size={27} />
          </div>
          <div>
            <strong>Offboarding Gatekeeper</strong>
            <span>Employee Offboarding Management</span>
          </div>
        </div>

        <div className="introduction-content">
          <div className="introduction-symbol">
            <ShieldCheck size={48} />
          </div>

          <p className="eyebrow">SECURE WORKFLOW MANAGEMENT</p>

          <h1>Manage employee offboarding with confidence.</h1>

          <p className="introduction-description">
            Coordinate HR, IT, and Finance activities through
            a structured and secure offboarding workflow.
          </p>
        </div>

        <div className="introduction-footer">
          Secure access · Role-based permissions · Workflow tracking
        </div>
      </section>

      <section className="login-section">
        <div className="login-card">
          <div className="login-heading">
            <div className="mobile-brand-icon">
              <ShieldCheck size={28} />
            </div>

            <span className="eyebrow">WELCOME BACK</span>

            <h2>
              {challenge
                ? 'Set your new password'
                : 'Sign in to your account'}
            </h2>

            <p>
              {challenge
                ? 'Your account requires a new password before you can continue.'
                : 'Enter your credentials to access the management system.'}
            </p>
          </div>

          {error && (
            <div className="error-message" role="alert">
              {error}
            </div>
          )}

          {challenge ? (
            <form onSubmit={handleNewPassword} className="login-form">
              <label htmlFor="new-password">New password</label>

              <div className="input-wrapper">
                <LockKeyhole size={18} />
                <input
                  id="new-password"
                  type="password"
                  value={newPassword}
                  onChange={(event) => setNewPassword(event.target.value)}
                  placeholder="Enter your new password"
                  minLength={12}
                  autoComplete="new-password"
                  required
                />
              </div>

              <p className="field-hint">
                Use at least 12 characters, including uppercase,
                lowercase letters and numbers.
              </p>

              <button className="submit-button" disabled={loading}>
                {loading ? (
                  <LoaderCircle className="spinner" size={19} />
                ) : (
                  <>
                    Set new password
                    <ArrowRight size={18} />
                  </>
                )}
              </button>

              <button
                type="button"
                className="back-button"
                onClick={() => {
                  setChallenge(false)
                  setNewPassword('')
                  setError('')
                }}
              >
                Back to sign in
              </button>
            </form>
          ) : (
            <form onSubmit={handleLogin} className="login-form">
              <label htmlFor="email">Email address</label>

              <div className="input-wrapper">
                <Mail size={18} />
                <input
                  id="email"
                  type="email"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  placeholder="name@company.com"
                  autoComplete="username"
                  required
                />
              </div>

              <label htmlFor="password">Password</label>

              <div className="input-wrapper">
                <LockKeyhole size={18} />
                <input
                  id="password"
                  type={showPassword ? 'text' : 'password'}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  placeholder="Enter your password"
                  autoComplete="current-password"
                  required
                />

                <button
                  type="button"
                  className="visibility-button"
                  onClick={() => setShowPassword((current) => !current)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                >
                  {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </div>

              <button className="submit-button" disabled={loading}>
                {loading ? (
                  <LoaderCircle className="spinner" size={19} />
                ) : (
                  <>
                    Sign in
                    <ArrowRight size={18} />
                  </>
                )}
              </button>
            </form>
          )}

          <div className="login-security">
            <ShieldCheck size={17} />
            <span>Protected by Amazon Cognito authentication</span>
          </div>
        </div>

        <footer className="login-footer">
          © 2026 Offboarding Gatekeeper
        </footer>
      </section>
    </main>
  )
}

export default App

