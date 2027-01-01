import assert from 'node:assert/strict'
import { test } from 'node:test'
import { explainBand, reviewsNeeded } from './calibration.js'

const rules = { target: 0.8, min_band_samples: 15 }

test('reviewsNeeded counts the reviews that could still clear the target', () => {
  // 15 of 15 is not enough: its lower bound is 79.6%.
  assert.equal(reviewsNeeded({ n: 0, agreed: 0 }, rules), 16)
  assert.equal(reviewsNeeded({ n: 15, agreed: 15 }, rules), 1)
  assert.equal(reviewsNeeded({ n: 16, agreed: 16 }, rules), 0)
  assert.equal(reviewsNeeded({ n: 5, agreed: 5 }, { ...rules, target: 0 }), 10)
  assert.ok(reviewsNeeded({ n: 10, agreed: 5 }, rules) > 16)
  assert.equal(reviewsNeeded({ n: 0, agreed: 0 }, { ...rules, target: 1 }), 10_000)
})

test('explainBand states the evidence for the band of this ticket', () => {
  const band = (lo, hi, n, rate, wilson_low, trusted) => ({ lo, hi, n, rate, wilson_low, trusted })
  const stats = {
    ...rules,
    models: [
      {
        model: 'm1',
        bands: [
          band(0, 0.5, 3, 1, 0.44, false),
          band(0.5, 0.6, 40, 0.5, 0.35, false),
          band(0.6, 0.7, 100, 0.95, 0.89, false),
          band(0.7, 0.8, 20, 0.85, 0.64, false),
          band(0.8, 0.9, 60, 0.92, 0.82, true),
          band(0.9, 1, 60, 0.95, 0.86, true),
        ],
      },
    ],
  }
  const explain = (confidence, model = 'm1') => explainBand(stats, { model, confidence })
  const plain = 'This model is right 92% of the time at this confidence; your target is 80%.'

  assert.equal(explain(0.8), plain)
  assert.match(explain(1), /right 95% of the time/)
  assert.match(explain(0.2), /Not enough reviewed tickets at this confidence yet \(3 of 15\)/)
  assert.match(explain(0.55), /right 50% .* target is 80%\.$/)
  assert.match(explain(0.65), /A higher confidence band is not proven yet/)
  assert.match(explain(0.75), /as low as 64%/)
  assert.match(explain(0.8, 'never seen'), /Not enough .* \(0 of 15\)/)
})
