import { fetchAuthSession } from 'aws-amplify/auth'

const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || ''
).replace(/\/+$/, '')

async function getAuthorizationHeaders() {
  if (!API_BASE_URL) {
    throw new Error('Missing API base URL configuration.')
  }

  const session = await fetchAuthSession()
  const idToken = session.tokens?.idToken

  if (!idToken) {
    throw new Error('Your session has expired. Please sign in again.')
  }

  return {
    Authorization: `Bearer ${idToken.toString()}`,
    Accept: 'application/json',
  }
}

async function apiRequest(path, options = {}) {
  const {
    method = 'GET',
    body,
    signal,
  } = options

  const headers = await getAuthorizationHeaders()

  if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  })

  const responseText = await response.text()
  let data = null

  if (responseText) {
    try {
      data = JSON.parse(responseText)
    } catch {
      data = { message: responseText }
    }
  }

  if (!response.ok) {
    const message =
      data?.message ||
      data?.error ||
      `API request failed with status ${response.status}.`

    const error = new Error(message)
    error.status = response.status
    error.details = data

    throw error
  }

  return data
}

export function createDeparture(payload) {
  return apiRequest('/departures', {
    method: 'POST',
    body: payload,
  })
}

export function listDepartures({ pageSize = 50, nextToken } = {}) {
  const params = new URLSearchParams({
    pageSize: String(pageSize),
  })

  if (nextToken) {
    params.set('nextToken', nextToken)
  }

  return apiRequest(`/departures?${params.toString()}`)
}

export function getDeparture(departureId) {
  return apiRequest(
    `/departures/${encodeURIComponent(departureId)}`,
  )
}

export function completeTask(departureId, taskId) {
  return apiRequest(
    `/departures/${encodeURIComponent(departureId)}/tasks/${encodeURIComponent(taskId)}/complete`,
    {
      method: 'POST',
    },
  )
}

export function waiveTask(departureId, taskId, reason) {
  return apiRequest(
    `/departures/${encodeURIComponent(departureId)}/tasks/${encodeURIComponent(taskId)}/waive`,
    {
      method: 'POST',
      body: { reason },
    },
  )
}
