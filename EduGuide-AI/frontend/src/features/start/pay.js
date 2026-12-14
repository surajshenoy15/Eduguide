import {api} from '../../lib/api'

function loadCashfree() {
  return new Promise((resolve, reject) => {
    if (window.Cashfree) return resolve(window.Cashfree)
    const script = document.createElement('script')
    script.src = 'https://sdk.cashfree.com/js/v3/cashfree.js'
    script.onload = () => resolve(window.Cashfree)
    script.onerror = () => { script.remove(); reject(Error('We could not open Cashfree. Check your connection and try again.')) }
    document.body.appendChild(script)
  })
}

/**
 * Pay for a saved report. With Cashfree the browser leaves for their checkout and comes back to
 * /payment-return; in simulated mode this returns the path to open next.
 */
export async function payFor(predictionId, phone) {
  const order = await api('/payments/create-order', {method: 'POST', body: {prediction_id: predictionId, phone}})
  if (order.demo) {
    const done = await api('/payments/demo/confirm/' + order.order_id, {method: 'POST', body: {}})
    return done.report_status === 'paid' ? '/report/' + predictionId : '/my-predictions'
  }
  const Cashfree = await loadCashfree()
  const result = await Cashfree({mode: order.cashfree_mode || 'sandbox'})
    .checkout({paymentSessionId: order.payment_session_id, redirectTarget: '_self'})
  if (result?.error) throw Error(result.error.message || 'The payment was not completed.')
  return null
}
