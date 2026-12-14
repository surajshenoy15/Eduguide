// The console has its own sign-in, separate from the website's student sign-in.
import {useEffect, useState} from 'react'
import {api} from '../../lib/api'

export function useStaff() {
  const [state, setState] = useState({user: null, loading: true, expired: false})
  useEffect(() => {
    let active = true
    api('/auth/admin/me', {silent: true}).then(r => active && setState({user: r.user, loading: false, expired: false}))
      .catch(() => active && setState({user: null, loading: false, expired: false}))
    const onExpired = e => { if (e.detail.staff) setState(old => ({user: null, loading: false, expired: Boolean(old.user)})) }
    window.addEventListener('eduguide:signed-out', onExpired)
    return () => { active = false; window.removeEventListener('eduguide:signed-out', onExpired) }
  }, [])
  const logout = async () => {
    await api('/auth/admin/logout', {method: 'POST', body: {}}).catch(() => {})
    setState({user: null, loading: false, expired: false})
  }
  return {...state, logout}
}
