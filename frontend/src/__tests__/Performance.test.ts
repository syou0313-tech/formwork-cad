/**
 * 10,000オブジェクト負荷テスト
 * Phase 2検証: 大量オブジェクトでのパフォーマンス確認
 */
import { describe, it, expect } from 'vitest'
import { CoordinateService } from '@/services/CoordinateService'

describe('パフォーマンステスト', () => {
    const service = new CoordinateService(50, 500, 500)

    it('10,000座標変換が100ms以内に完了する', () => {
        const COUNT = 10000
        const points = Array.from({ length: COUNT }, () => ({
            x: Math.random() * 100 - 50,
            y: Math.random() * 50,
            z: Math.random() * 100 - 50,
        }))

        const start = performance.now()

        points.forEach(point => {
            service.worldToScreen(point)
        })

        const elapsed = performance.now() - start

        console.log(`10,000座標変換: ${elapsed.toFixed(2)}ms`)
        expect(elapsed).toBeLessThan(100) // 100ms以内
    })

    it('10,000オブジェクトの座標データ生成がメモリ内で完了する', () => {
        const COUNT = 10000
        const members: Array<{
            id: string
            type: string
            pos_x: number
            pos_y: number
            pos_z: number
            width: number
            depth: number
        }> = []

        const start = performance.now()

        for (let i = 0; i < COUNT; i++) {
            members.push({
                id: `member-${i}`,
                type: i % 5 === 0 ? 'COL' : i % 4 === 0 ? 'WAL' : 'BEM',
                pos_x: (i % 100) * 5,
                pos_y: 0,
                pos_z: Math.floor(i / 100) * 5,
                width: 0.5,
                depth: 0.5,
            })
        }

        const elapsed = performance.now() - start

        console.log(`10,000オブジェクト生成: ${elapsed.toFixed(2)}ms`)
        expect(members.length).toBe(COUNT)
        expect(elapsed).toBeLessThan(100) // 100ms以内
    })

    it('10,000回の往復変換で精度が維持される', () => {
        const original = { x: 12.345, y: 6.789, z: -23.456 }

        for (let i = 0; i < 10000; i++) {
            const screen = service.worldToScreen(original)
            const world = service.screenToWorld(screen, original.z)

            // 最終回のみ精度確認
            if (i === 9999) {
                expect(world.x).toBeCloseTo(original.x, 10)
                expect(world.y).toBeCloseTo(original.y, 10)
            }
        }
    })
})
