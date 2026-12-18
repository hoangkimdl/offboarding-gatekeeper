import { useCallback, useEffect, useState } from 'react'
import {
  Activity,
  ArrowRight,
  CalendarDays,
  CheckCircle2,
  ClipboardList,
  FilePlus2,
  Filter,
  LayoutDashboard,
  LogOut,
  Search,
  ShieldCheck,
  Users,
  XCircle,
} from 'lucide-react'
import {
  createDeparture,
  getDeparture,
  listDepartures,
  completeTask,
  waiveTask,
} from '../services/api'
import './Dashboard.css'

const ROLE_NAMES = {
  hr: 'Human Resources',
  it: 'IT Operations',
  finance: 'Finance',
}

const EMPTY_FORM = {
  employeeId: '',
  employeeName: '',
  department: '',
  jobTitle: '',
  lastWorkingDate: '',
}

const PAGE_TITLES = {
  dashboard: 'Dashboard',
  departures: 'Departures',
  tasks: 'Task Management',
}

function formatDate(value) {
  if (!value) return 'Not provided'

  const date = new Date(`${value}T00:00:00`)

  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleDateString('en-GB', {
        day: '2-digit',
        month: 'short',
        year: 'numeric',
      })
}

function StatusBadge({ status }) {
  const normalized = String(status || '').toUpperCase()

  return (
    <span className={`status-badge status-${normalized.toLowerCase()}`}>
      {normalized || 'UNKNOWN'}
    </span>
  )
}

function PageHeading({ eyebrow, title, description }) {
  return (
    <div className="page-heading">
      <span className="dashboard-eyebrow">{eyebrow}</span>
      <h2>{title}</h2>
      <p>{description}</p>
    </div>
  )
}

function PanelHeading({ icon: Icon, title, description }) {
  return (
    <div className="panel-heading">
      <div className="panel-icon">
        <Icon size={21} />
      </div>
      <div>
        <h2>{title}</h2>
        <p>{description}</p>
      </div>
    </div>
  )
}

function DepartureDetails({ departure, onViewTasks }) {
  return (
    <section className="dashboard-panel result-panel">
      <div className="result-heading">
        <div>
          <span className="dashboard-eyebrow">DEPARTURE DETAILS</span>
          <h3>{departure.employeeName}</h3>
          <p>{departure.departureId}</p>
        </div>
        <StatusBadge status={departure.status} />
      </div>

      <div className="departure-information">
        <div className="information-item">
          <span>Employee ID</span>
          <strong>{departure.employeeId}</strong>
        </div>

        <div className="information-item">
          <span>Department</span>
          <strong>{departure.department}</strong>
        </div>

        <div className="information-item">
          <span>Job Title</span>
          <strong>{departure.jobTitle || 'Not provided'}</strong>
        </div>

        <div className="information-item">
          <span>Last Working Date</span>
          <strong>{formatDate(departure.lastWorkingDate)}</strong>
        </div>
      </div>

      <div className="departure-card-footer">
        <span>Departure information loaded successfully.</span>
        <button
          type="button"
          className="primary-action"
          onClick={onViewTasks}
        >
          View Tasks
          <ArrowRight size={17} />
        </button>
      </div>
    </section>
  )
}

function DashboardHome({
  authUser,
  departureResult,
  departures,
  departuresLoading,
  departuresHasMore,
  onRefreshDepartures,
  onLoadMoreDepartures,
  onSelectDeparture,
  onNavigate,
}) {
  const isHR = authUser.role === 'hr'
  const departure = departureResult?.departure
  const tasks = departureResult?.tasks || []

  const doneCount = tasks.filter(
    (task) => task.status === 'DONE',
  ).length

  const openTaskCount = tasks.filter(
    (task) => task.status === 'OPEN',
  ).length

  const waivedCount = tasks.filter(
    (task) => task.status === 'WAIVED',
  ).length

  const loadedOpenCount = departures.filter(
    (item) => item.status === 'OPEN',
  ).length

  const loadedCompletedCount = departures.filter(
    (item) => item.status === 'COMPLETED',
  ).length

  const displayedDepartures = departures.slice(0, 5)

  return (
    <>
      <section className="dashboard-welcome">
        <div>
          <span className="dashboard-eyebrow">
            {ROLE_NAMES[authUser.role] || 'WORKSPACE'}
          </span>

          <h1>Welcome to your workspace</h1>

          <p>
            Coordinate employee offboarding activities and
            track responsibilities across departments.
          </p>
        </div>

        <div className="welcome-shield">
          <ShieldCheck size={42} />
        </div>
      </section>

      {isHR ? (
        <>
          <div className="overview-grid">
            <article className="overview-card">
              <div className="overview-card-icon">
                <Users size={21} />
              </div>
              <span className="overview-card-label">
                LOADED RECORDS
              </span>
              <strong>{departures.length}</strong>
              <p>
                {departuresHasMore
                  ? 'More records are available on the next page.'
                  : 'All available records have been loaded.'}
              </p>
            </article>

            <article className="overview-card">
              <div className="overview-card-icon">
                <Activity size={21} />
              </div>
              <span className="overview-card-label">
                OPEN WORKFLOWS
              </span>
              <strong>{loadedOpenCount}</strong>
              <p>Open workflows among loaded records.</p>
            </article>

            <article className="overview-card">
              <div className="overview-card-icon">
                <CheckCircle2 size={21} />
              </div>
              <span className="overview-card-label">
                COMPLETED WORKFLOWS
              </span>
              <strong>{loadedCompletedCount}</strong>
              <p>Completed workflows among loaded records.</p>
            </article>
          </div>

          <section className="dashboard-panel">
            <div className="dashboard-home-section-heading">
              <PanelHeading
                icon={Users}
                title="Departure Records"
                description="Review employee departure workflows loaded from the system."
              />

              <button
                type="button"
                className="departure-action-button"
                onClick={onRefreshDepartures}
                disabled={departuresLoading}
              >
                {departuresLoading ? 'Refreshing...' : 'Refresh'}
              </button>
            </div>

            <p className="dashboard-home-caption">
              {departuresHasMore
                ? 'Showing loaded records. Additional records are available.'
                : `Showing ${departures.length} loaded departure records.`}
            </p>

            {departuresLoading && departures.length === 0 ? (
              <div className="departure-list-empty">
                Loading departure records...
              </div>
            ) : displayedDepartures.length === 0 ? (
              <div className="departure-list-empty">
                No departure records are currently available.
              </div>
            ) : (
              <div className="departure-table-wrapper">
                <table className="departure-table">
                  <thead>
                    <tr>
                      <th>Employee</th>
                      <th>Department</th>
                      <th>Last Working Date</th>
                      <th>Open / Total</th>
                      <th>Status</th>
                      <th>Action</th>
                    </tr>
                  </thead>

                  <tbody>
                    {displayedDepartures.map((item) => (
                      <tr key={item.departureId}>
                        <td>
                          <strong>{item.employeeName}</strong>
                          <small>{item.employeeId}</small>
                        </td>

                        <td>{item.department}</td>
                        <td>{formatDate(item.lastWorkingDate)}</td>

                        <td>
                          {item.openCount ?? '?'} / {item.totalTasks ?? '?'}
                        </td>

                        <td>
                          <StatusBadge status={item.status} />
                        </td>

                        <td>
                          <button
                            type="button"
                            className="departure-action-button"
                            onClick={() => {
                              onSelectDeparture(item.departureId)
                              onNavigate('departures')
                            }}
                            disabled={departuresLoading}
                          >
                            View
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <div className="dashboard-home-list-footer">
              <span>
                {departures.length} records loaded
              </span>

              <div>
                {departuresHasMore && (
                  <button
                    type="button"
                    className="departure-action-button"
                    onClick={onLoadMoreDepartures}
                    disabled={departuresLoading}
                  >
                    {departuresLoading ? 'Loading...' : 'Load More'}
                  </button>
                )}

                <button
                  type="button"
                  className="primary-action"
                  onClick={() => onNavigate('departures')}
                >
                  Manage Departures
                  <ArrowRight size={17} />
                </button>
              </div>
            </div>
          </section>
        </>
      ) : (
        <div className="overview-grid">
          <article className="overview-card">
            <div className="overview-card-icon">
              <Users size={21} />
            </div>
            <span className="overview-card-label">YOUR ROLE</span>
            <strong>{ROLE_NAMES[authUser.role] || 'User'}</strong>
            <p>Access is controlled by your assigned Cognito role.</p>
          </article>

          <article className="overview-card">
            <div className="overview-card-icon">
              <Activity size={21} />
            </div>
            <span className="overview-card-label">SELECTED DEPARTURE</span>
            <strong>{departure?.employeeName || 'None selected'}</strong>
            <p>
              {departure?.departureId ||
                'Search for a Departure to view its information.'}
            </p>
          </article>

          <article className="overview-card">
            <div className="overview-card-icon">
              <ClipboardList size={21} />
            </div>
            <span className="overview-card-label">VISIBLE TASKS</span>
            <strong>{departureResult ? tasks.length : '?'}</strong>
            <p>
              {departureResult
                ? `${doneCount} done ? ${openTaskCount} open ? ${waivedCount} waived`
                : 'Task information appears after a Departure is loaded.'}
            </p>
          </article>
        </div>
      )}

      <section className="dashboard-panel">
        <PanelHeading
          icon={Activity}
          title="Quick Access"
          description="Open a workspace section to continue managing offboarding activities."
        />

        <div className="quick-actions">
          <button
            type="button"
            className="quick-action-card"
            onClick={() => onNavigate('departures')}
          >
            <FilePlus2 size={23} />
            <span>
              <strong>Manage Departures</strong>
              <small>
                {authUser.role === 'hr'
                  ? 'Create or search for an employee Departure.'
                  : 'Search and open employee Departure workflows.'}
              </small>
            </span>
            <ArrowRight size={18} />
          </button>

          <button
            type="button"
            className="quick-action-card"
            onClick={() => onNavigate('tasks')}
          >
            <ClipboardList size={23} />
            <span>
              <strong>Task Management</strong>
              <small>Review and process assigned offboarding tasks.</small>
            </span>
            <ArrowRight size={18} />
          </button>
        </div>
      </section>
    </>
  )
}
function DeparturesPage({
  isHR,
  form,
  onFormChange,
  onCreate,
  creating,
  departureId,
  onDepartureIdChange,
  onSearch,
  searching,
  departure,
  departures,
  departuresLoading,
  departuresHasMore,
  onRefreshDepartures,
  onLoadMoreDepartures,
  onSelectDeparture,
  onViewTasks,
}) {
  return (
    <>
      <PageHeading
        eyebrow="EMPLOYEE WORKFLOW"
        title="Departures"
        description="Create an employee offboarding workflow or retrieve an existing Departure."
      />

      {isHR ? (
        <section className="dashboard-panel">
          <PanelHeading
            icon={FilePlus2}
            title="Create New Departure"
            description="Enter employee information to start an offboarding workflow."
          />

          <form className="departure-form" onSubmit={onCreate}>
            <div className="form-grid">
              <div className="form-field">
                <label htmlFor="employeeId">Employee ID *</label>
                <input
                  id="employeeId"
                  name="employeeId"
                  value={form.employeeId}
                  onChange={onFormChange}
                  placeholder="e.g. EMP-001"
                  maxLength={64}
                  required
                />
              </div>

              <div className="form-field">
                <label htmlFor="employeeName">Employee Name *</label>
                <input
                  id="employeeName"
                  name="employeeName"
                  value={form.employeeName}
                  onChange={onFormChange}
                  placeholder="Full name"
                  maxLength={150}
                  required
                />
              </div>

              <div className="form-field">
                <label htmlFor="department">Department *</label>
                <input
                  id="department"
                  name="department"
                  value={form.department}
                  onChange={onFormChange}
                  placeholder="e.g. Engineering"
                  maxLength={100}
                  required
                />
              </div>

              <div className="form-field">
                <label htmlFor="jobTitle">Job Title</label>
                <input
                  id="jobTitle"
                  name="jobTitle"
                  value={form.jobTitle}
                  onChange={onFormChange}
                  placeholder="e.g. Software Engineer"
                  maxLength={100}
                />
              </div>

              <div className="form-field">
                <label htmlFor="lastWorkingDate">
                  Last Working Date *
                </label>
                <input
                  id="lastWorkingDate"
                  name="lastWorkingDate"
                  type="date"
                  value={form.lastWorkingDate}
                  onChange={onFormChange}
                  required
                />
              </div>
            </div>

            <div className="form-footer">
              <span className="required-note">* Required fields</span>
              <button
                type="submit"
                className="primary-action"
                disabled={creating}
              >
                {creating ? 'Creating...' : 'Create Departure'}
                <ArrowRight size={17} />
              </button>
            </div>
          </form>
        </section>
      ) : (
        <section className="dashboard-panel">
          <PanelHeading
            icon={ShieldCheck}
            title="Role-based access"
            description="Creating a Departure is restricted to the HR role. You can search and view Departures available to your account."
          />
        </section>
      )}

      <section className="dashboard-panel">
        <PanelHeading
          icon={Search}
          title="Find Departure"
          description="Retrieve a Departure by its unique ID."
        />

        <form className="search-form" onSubmit={onSearch}>
          <div className="search-input">
            <Search size={18} />
            <input
              className="search-input-field"
              type="text"
              value={departureId}
              onChange={(event) => onDepartureIdChange(event.target.value)}
              placeholder="Enter Departure ID"
              required
            />
          </div>

          <button
            type="submit"
            className="primary-action"
            disabled={searching}
          >
            {searching ? 'Searching...' : 'Search'}
            <ArrowRight size={17} />
          </button>
        </form>
      </section>

      {isHR && (
        <section className="dashboard-panel">
          <PanelHeading
            icon={Users}
            title="Departure Register"
            description="Browse employee departure records and open a workflow to review its details."
          />

          <div className="departure-list-toolbar">
            <span>{departures.length} records loaded</span>

            <button
              type="button"
              className="departure-action-button"
              onClick={onRefreshDepartures}
              disabled={departuresLoading}
            >
              {departuresLoading ? 'Refreshing...' : 'Refresh List'}
            </button>
          </div>

          {departuresLoading && departures.length === 0 ? (
            <div className="departure-list-empty">
              Loading departure records...
            </div>
          ) : departures.length === 0 ? (
            <div className="departure-list-empty">
              No departure records found.
            </div>
          ) : (
            <div className="departure-table-wrapper">
              <table className="departure-table">
                <thead>
                  <tr>
                    <th>Employee</th>
                    <th>Employee ID</th>
                    <th>Department</th>
                    <th>Last Working Date</th>
                    <th>Open / Total Tasks</th>
                    <th>Status</th>
                    <th>Action</th>
                  </tr>
                </thead>

                <tbody>
                  {departures.map((item) => (
                    <tr key={item.departureId}>
                      <td>
                        <strong>{item.employeeName}</strong>
                        <small>{item.departureId}</small>
                      </td>

                      <td>{item.employeeId}</td>
                      <td>{item.department}</td>
                      <td>{formatDate(item.lastWorkingDate)}</td>

                      <td>
                        {item.openCount ?? '?'} / {item.totalTasks ?? '?'}
                      </td>

                      <td>
                        <StatusBadge status={item.status} />
                      </td>

                      <td>
                        <button
                          type="button"
                          className="departure-action-button"
                          disabled={searching}
                          onClick={() => onSelectDeparture(item.departureId)}
                        >
                          View
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {departuresHasMore && (
            <div className="departure-pagination">
              <button
                type="button"
                className="departure-action-button"
                onClick={onLoadMoreDepartures}
                disabled={departuresLoading}
              >
                {departuresLoading ? 'Loading...' : 'Load More'}
              </button>
            </div>
          )}

          {departuresLoading && departures.length > 0 && (
            <p className="departure-loading-note">
              Updating departure records...
            </p>
          )}
        </section>
      )}

      {departure && (
        <DepartureDetails
          departure={departure}
          onViewTasks={onViewTasks}
        />
      )}
    </>
  )
}

function TaskCard({
  task,
  authUser,
  isHR,
  processing,
  waivingTaskId,
  waiverReason,
  onComplete,
  onStartWaive,
  onReasonChange,
  onWaive,
  onCancelWaive,
}) {
  const canComplete =
    task.status === 'OPEN' &&
    task.ownerRole === authUser.role

  const canWaive = isHR && task.status === 'OPEN'
  const busy = processing === task.taskId

  return (
    <article className="task-card">
      <div className="task-card-main">
        <div className="task-title-row">
          <h4>{task.title || task.taskId}</h4>
          <StatusBadge status={task.status} />
        </div>

        <p className="task-description">{task.description}</p>

        <div className="task-metadata">
          <span>
            <Users size={14} />
            {String(task.ownerRole || 'UNASSIGNED').toUpperCase()}
          </span>

          <span>
            <CalendarDays size={14} />
            Due {formatDate(task.dueDate)}
          </span>
        </div>
      </div>

      {(canComplete || canWaive) && (
        <div className="task-actions">
          {canComplete && (
            <button
              type="button"
              className="primary-action"
              disabled={busy}
              onClick={() => onComplete(task)}
            >
              {busy ? 'Saving...' : 'Complete'}
            </button>
          )}

          {canWaive && (
            <button
              type="button"
              className="waive-button"
              disabled={busy}
              onClick={() => onStartWaive(task.taskId)}
            >
              Waive
            </button>
          )}
        </div>
      )}

      {waivingTaskId === task.taskId && (
        <form className="waiver-form" onSubmit={onWaive}>
          <label htmlFor={`reason-${task.taskId}`}>
            Reason for waiving this task
          </label>

          <textarea
            id={`reason-${task.taskId}`}
            value={waiverReason}
            onChange={(event) => onReasonChange(event.target.value)}
            placeholder="Enter the reason..."
            maxLength={1000}
            required
          />

          <div className="waiver-actions">
            <button
              type="button"
              className="cancel-button"
              onClick={onCancelWaive}
              disabled={busy}
            >
              Cancel
            </button>

            <button
              type="submit"
              className="waive-confirm-button"
              disabled={busy}
            >
              {busy ? 'Saving...' : 'Confirm Waive'}
            </button>
          </div>
        </form>
      )}
    </article>
  )
}

function TaskManagementPage({
  authUser,
  isHR,
  departureId,
  onDepartureIdChange,
  onSearch,
  searching,
  departure,
  tasks,
  statusFilter,
  onStatusFilterChange,
  processingTask,
  waivingTaskId,
  waiverReason,
  onCompleteTask,
  onStartWaive,
  onReasonChange,
  onWaiveTask,
  onCancelWaive,
}) {
  const filteredTasks = statusFilter === 'ALL'
    ? tasks
    : tasks.filter((task) => task.status === statusFilter)

  const doneCount = tasks.filter(
    (task) => task.status === 'DONE',
  ).length

  const openCount = tasks.filter(
    (task) => task.status === 'OPEN',
  ).length

  const waivedCount = tasks.filter(
    (task) => task.status === 'WAIVED',
  ).length

  return (
    <>
      <PageHeading
        eyebrow="WORKFLOW OPERATIONS"
        title="Task Management"
        description="Review task assignments, monitor progress and process tasks according to your role."
      />

      <section className="dashboard-panel">
        <PanelHeading
          icon={Search}
          title="Load Departure Tasks"
          description="Enter a Departure ID to retrieve the tasks available to your role."
        />

        <form className="search-form" onSubmit={onSearch}>
          <div className="search-input">
            <Search size={18} />
            <input
              className="search-input-field"
              type="text"
              value={departureId}
              onChange={(event) => onDepartureIdChange(event.target.value)}
              placeholder="Enter Departure ID"
              required
            />
          </div>

          <button
            type="submit"
            className="primary-action"
            disabled={searching}
          >
            {searching ? 'Loading...' : 'Load Tasks'}
            <ArrowRight size={17} />
          </button>
        </form>
      </section>

      {!departure ? (
        <section className="dashboard-panel">
          <div className="empty-state">
            <ClipboardList size={30} />
            <p>Enter a Departure ID above to view its task checklist.</p>
          </div>
        </section>
      ) : (
        <section className="dashboard-panel">
          <div className="result-heading">
            <div>
              <span className="dashboard-eyebrow">TASK CHECKLIST</span>
              <h3>{departure.employeeName}</h3>
              <p>
                {departure.departureId} · {departure.department}
              </p>
            </div>
            <StatusBadge status={departure.status} />
          </div>

          <div className="task-summary">
            <div className="task-summary-item">
              Visible Tasks <strong>{tasks.length}</strong>
            </div>
            <div className="task-summary-item">
              Open <strong>{openCount}</strong>
            </div>
            <div className="task-summary-item">
              Done <strong>{doneCount}</strong>
            </div>
            <div className="task-summary-item">
              Waived <strong>{waivedCount}</strong>
            </div>
          </div>

          <div className="task-list-heading">
            <div>
              <h3>Assigned Tasks</h3>
              <p>
                Tasks returned by the API for your account role.
              </p>
            </div>
            <span>{filteredTasks.length} shown</span>
          </div>

          <div className="task-filter-toolbar">
            <span>
              <Filter size={16} />
              Filter by status
            </span>

            {['ALL', 'OPEN', 'DONE', 'WAIVED'].map((status) => (
              <button
                type="button"
                key={status}
                className={
                  statusFilter === status
                    ? 'task-filter-button active'
                    : 'task-filter-button'
                }
                onClick={() => onStatusFilterChange(status)}
              >
                {status === 'ALL' ? 'All' : status}
              </button>
            ))}
          </div>

          <div className="task-list">
            {filteredTasks.map((task) => (
              <TaskCard
                key={task.taskId}
                task={task}
                authUser={authUser}
                isHR={isHR}
                processing={processingTask}
                waivingTaskId={waivingTaskId}
                waiverReason={waiverReason}
                onComplete={onCompleteTask}
                onStartWaive={onStartWaive}
                onReasonChange={onReasonChange}
                onWaive={onWaiveTask}
                onCancelWaive={onCancelWaive}
              />
            ))}

            {filteredTasks.length === 0 && (
              <p className="empty-state">
                No tasks match the selected status.
              </p>
            )}
          </div>
        </section>
      )}
    </>
  )
}

function Dashboard({ authUser, onSignOut }) {
  const isHR = authUser.role === 'hr'

  const [activePage, setActivePage] = useState('dashboard')

  const [form, setForm] = useState(EMPTY_FORM)
  const [departureId, setDepartureId] = useState('')
  const [departureResult, setDepartureResult] = useState(null)

  const [departures, setDepartures] = useState([])
  const [departuresNextToken, setDeparturesNextToken] = useState(null)
  const [departuresHasMore, setDeparturesHasMore] = useState(false)
  const [departuresLoading, setDeparturesLoading] = useState(false)

  const [creating, setCreating] = useState(false)
  const [searching, setSearching] = useState(false)
  const [processingTask, setProcessingTask] = useState(null)

  const [notice, setNotice] = useState(null)
  const [error, setError] = useState(null)

  const [waivingTaskId, setWaivingTaskId] = useState(null)
  const [waiverReason, setWaiverReason] = useState('')
  const [statusFilter, setStatusFilter] = useState('ALL')

  const departure = departureResult?.departure
  const tasks = departureResult?.tasks || []

  function navigateTo(page) {
    setActivePage(page)
    setError(null)
    setNotice(null)

    if (page === 'departures' && isHR) {
      loadDepartures()
    }
  }

  async function loadDeparture(id) {
    const result = await getDeparture(id)
    setDepartureResult(result)
    setDepartureId(id)
    setStatusFilter('ALL')
    return result
  }


  const loadDepartures = useCallback(async ({
    nextToken = null,
    append = false,
  } = {}) => {
    if (authUser.role !== 'hr') return

    setDeparturesLoading(true)
    setError(null)

    try {
      const result = await listDepartures({
        pageSize: 50,
        nextToken: nextToken || undefined,
      })

      const items = Array.isArray(result?.items)
        ? result.items
        : []

      setDepartures((current) =>
        append ? [...current, ...items] : items,
      )

      setDeparturesNextToken(result?.nextToken || null)
      setDeparturesHasMore(
        Boolean(result?.hasMore && result?.nextToken),
      )
    } catch (err) {
      setError(err.message || 'Unable to load departure records.')
    } finally {
      setDeparturesLoading(false)
    }
  }, [authUser.role])

  useEffect(() => {
    if (isHR) {
      loadDepartures()
    }
  }, [isHR, loadDepartures])
  function handleLoadMoreDepartures() {
    if (!departuresNextToken || departuresLoading) return

    loadDepartures({
      nextToken: departuresNextToken,
      append: true,
    })
  }

  async function handleSelectDeparture(id) {
    const selectedId = String(id || '').trim()
    if (!selectedId) return

    setSearching(true)
    setError(null)
    setNotice(null)

    try {
      await loadDeparture(selectedId)

      setNotice({
        type: 'success',
        text: 'Departure details loaded successfully.',
      })
    } catch (err) {
      setError(err.message || 'Unable to retrieve Departure.')
    } finally {
      setSearching(false)
    }
  }

  function handleFormChange(event) {
    const { name, value } = event.target

    setForm((current) => ({
      ...current,
      [name]: value,
    }))
  }

  async function handleCreateDeparture(event) {
    event.preventDefault()

    setCreating(true)
    setError(null)
    setNotice(null)

    try {
      const payload = {
        employeeId: form.employeeId.trim(),
        employeeName: form.employeeName.trim(),
        department: form.department.trim(),
        lastWorkingDate: form.lastWorkingDate,
      }

      if (form.jobTitle.trim()) {
        payload.jobTitle = form.jobTitle.trim()
      }

      const result = await createDeparture(payload)

      if (!result?.departureId) {
        throw new Error('The API did not return a Departure ID.')
      }

      setForm(EMPTY_FORM)

      await loadDeparture(result.departureId)
      await loadDepartures()

      setNotice({
        type: 'success',
        text: `Departure created successfully: ${result.departureId}`,
      })
    } catch (err) {
      setError(err.message || 'Unable to create Departure.')
    } finally {
      setCreating(false)
    }
  }

  async function handleSearch(event) {
    event.preventDefault()

    const id = departureId.trim()

    if (!id) {
      setError('Please enter a Departure ID.')
      return
    }

    setSearching(true)
    setError(null)
    setNotice(null)

    try {
      await loadDeparture(id)
    } catch (err) {
      setError(err.message || 'Unable to retrieve Departure.')
    } finally {
      setSearching(false)
    }
  }

  async function handleCompleteTask(task) {
    const currentId = departureResult?.departure?.departureId

    if (!currentId || !task.taskId) return

    setProcessingTask(task.taskId)
    setError(null)
    setNotice(null)

    try {
      await completeTask(currentId, task.taskId)

      await loadDeparture(currentId)

      setNotice({
        type: 'success',
        text: 'Task completed successfully.',
      })
    } catch (err) {
      setError(err.message || 'Unable to complete task.')
    } finally {
      setProcessingTask(null)
    }
  }

  async function handleWaiveTask(event) {
    event.preventDefault()

    const currentId = departureResult?.departure?.departureId
    const reason = waiverReason.trim()

    if (!currentId || !waivingTaskId) return

    if (!reason) {
      setError('Please provide a reason for waiving this task.')
      return
    }

    setProcessingTask(waivingTaskId)
    setError(null)
    setNotice(null)

    try {
      await waiveTask(currentId, waivingTaskId, reason)

      setWaivingTaskId(null)
      setWaiverReason('')

      await loadDeparture(currentId)

      setNotice({
        type: 'success',
        text: 'Task waived successfully.',
      })
    } catch (err) {
      setError(err.message || 'Unable to waive task.')
    } finally {
      setProcessingTask(null)
    }
  }

  const pageTitle = PAGE_TITLES[activePage]

  return (
    <div className="dashboard-shell">
      <aside className="dashboard-sidebar">
        <div className="sidebar-brand">
          <div className="sidebar-brand-icon">
            <ShieldCheck size={25} />
          </div>

          <div>
            <strong>Offboarding</strong>
            <span>Gatekeeper</span>
          </div>
        </div>

        <div className="sidebar-section-label">WORKSPACE</div>

        <nav className="sidebar-navigation" aria-label="Workspace navigation">
          <button
            type="button"
            className={`sidebar-nav-item ${
              activePage === 'dashboard' ? 'active' : ''
            }`}
            aria-current={activePage === 'dashboard' ? 'page' : undefined}
            onClick={() => navigateTo('dashboard')}
          >
            <LayoutDashboard size={18} />
            <span>Dashboard</span>
          </button>

          <button
            type="button"
            className={`sidebar-nav-item ${
              activePage === 'departures' ? 'active' : ''
            }`}
            aria-current={activePage === 'departures' ? 'page' : undefined}
            onClick={() => navigateTo('departures')}
          >
            <Users size={18} />
            <span>Departures</span>
          </button>

          <button
            type="button"
            className={`sidebar-nav-item ${
              activePage === 'tasks' ? 'active' : ''
            }`}
            aria-current={activePage === 'tasks' ? 'page' : undefined}
            onClick={() => navigateTo('tasks')}
          >
            <ClipboardList size={18} />
            <span>Task Management</span>
          </button>
        </nav>

        <div className="sidebar-user">
          <div className="avatar">
            {authUser.role?.slice(0, 2).toUpperCase() || 'US'}
          </div>

          <div className="sidebar-user-info">
            <strong>{authUser.email || authUser.username}</strong>
            <span>{ROLE_NAMES[authUser.role] || 'User'}</span>
          </div>
        </div>
      </aside>

      <main className="dashboard-main">
        <header className="dashboard-topbar">
          <div>
            <span className="breadcrumb">
              Workspace / <strong>{pageTitle}</strong>
            </span>
            <h1>{pageTitle}</h1>
          </div>

          <button
            className="signout-button"
            type="button"
            onClick={onSignOut}
          >
            <LogOut size={17} />
            Sign out
          </button>
        </header>

        <div className="dashboard-content">
          {(error || notice) && (
            <div
              className={`dashboard-alert ${
                error ? 'alert-error' : 'alert-success'
              }`}
              role={error ? 'alert' : 'status'}
            >
              {error ? <XCircle size={18} /> : <CheckCircle2 size={18} />}
              <span>{error || notice.text}</span>

              <button
                type="button"
                onClick={() => {
                  setError(null)
                  setNotice(null)
                }}
                aria-label="Dismiss notification"
              >
                <XCircle size={16} />
              </button>
            </div>
          )}

          {activePage === 'dashboard' && (
            <DashboardHome
              authUser={authUser}
              departureResult={departureResult}
              departures={departures}
              departuresLoading={departuresLoading}
              departuresHasMore={departuresHasMore}
              onRefreshDepartures={() => loadDepartures()}
              onLoadMoreDepartures={handleLoadMoreDepartures}
              onSelectDeparture={handleSelectDeparture}
              onNavigate={navigateTo}
            />
          )}

          {activePage === 'departures' && (
            <DeparturesPage
              isHR={isHR}
              form={form}
              onFormChange={handleFormChange}
              onCreate={handleCreateDeparture}
              creating={creating}
              departureId={departureId}
              onDepartureIdChange={setDepartureId}
              onSearch={handleSearch}
              searching={searching}
              departure={departure}
              departures={departures}
              departuresLoading={departuresLoading}
              departuresHasMore={departuresHasMore}
              onRefreshDepartures={() => loadDepartures()}
              onLoadMoreDepartures={handleLoadMoreDepartures}
              onSelectDeparture={handleSelectDeparture}
              onViewTasks={() => navigateTo('tasks')}
            />
          )}

          {activePage === 'tasks' && (
            <TaskManagementPage
              authUser={authUser}
              isHR={isHR}
              departureId={departureId}
              onDepartureIdChange={setDepartureId}
              onSearch={handleSearch}
              searching={searching}
              departure={departure}
              tasks={tasks}
              statusFilter={statusFilter}
              onStatusFilterChange={setStatusFilter}
              processingTask={processingTask}
              waivingTaskId={waivingTaskId}
              waiverReason={waiverReason}
              onCompleteTask={handleCompleteTask}
              onStartWaive={(taskId) => {
                setWaivingTaskId(taskId)
                setWaiverReason('')
                setError(null)
                setNotice(null)
              }}
              onReasonChange={setWaiverReason}
              onWaiveTask={handleWaiveTask}
              onCancelWaive={() => {
                setWaivingTaskId(null)
                setWaiverReason('')
              }}
            />
          )}

          <footer className="dashboard-footer">
            Offboarding Gatekeeper · Secure workflow management
          </footer>
        </div>
      </main>
    </div>
  )
}

export default Dashboard
