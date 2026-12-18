import { fetchAuthSession } from 'aws-amplify/auth'

export async function inspectCurrentAuth() {
  const session = await fetchAuthSession()
  const claims = session.tokens?.idToken?.payload

  return {
    email: claims?.email ?? null,
    sub: claims?.sub ?? null,
    groups: claims?.['cognito:groups'] ?? [],
  }
}
