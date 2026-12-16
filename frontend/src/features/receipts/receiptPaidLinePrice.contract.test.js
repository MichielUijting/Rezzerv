import assert from 'node:assert/strict'
import { signedReceiptLinePrice } from './receiptPaidLinePrice.js'

const product = { line_role: 'product', inventory_eligible: 1, discount_amount: -1 }
assert.deepEqual(signedReceiptLinePrice(product, { gross: 5, quantity: 2, reconciled: true }), { amount: 4, unitPrice: 2 })
assert.equal(signedReceiptLinePrice(product, { gross: 5, quantity: 2, reconciled: false }), null)
assert.equal(signedReceiptLinePrice({ ...product, discount_amount: 1 }, { gross: 4, quantity: 2, reconciled: true }), null)
assert.equal(signedReceiptLinePrice({ ...product, line_role: 'financial' }, { gross: 5, quantity: 2, reconciled: true }), null)
assert.equal(signedReceiptLinePrice(product, { gross: 0.5, quantity: 1, reconciled: true }), null)
console.log('RECEIPT_PAID_LINE_PRICE_CONTRACT_GREEN')
