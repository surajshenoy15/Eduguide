import {useEffect, useState} from 'react'
import {api, rupees} from './api'

let latest = null

/** Public settings such as the report price, which the super admin can change at any time. */
export function useConfig() {
  const [config, setConfig] = useState(latest)
  useEffect(() => {
    let active = true
    api('/config/public', {silent: true}).then(c => { latest = c; if (active) setConfig(c) }).catch(() => {})
    return () => { active = false }
  }, [])
  return config
}

/** "₹49", or an empty string until the price is known, so a wrong price never shows. */
export const priceLabel = config => (config?.price_inr == null ? '' : rupees(config.price_inr))
