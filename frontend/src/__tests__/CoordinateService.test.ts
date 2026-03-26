/**
 * CoordinateService 単体テスト
 * 100%カバレッジ目標
 */
import { describe, it, expect, beforeEach } from 'vitest'
import { CoordinateService } from '@/services/CoordinateService'

describe('CoordinateService', () => {
    let service: CoordinateService

    beforeEach(() => {
        // デフォルト: scale=50, origin=(500, 500)
        service = new CoordinateService(50, 500, 500)
    })

    describe('worldToScreen', () => {
        it('原点(0,0,0)がキャンバス中央に変換される', () => {
            const result = service.worldToScreen({ x: 0, y: 0, z: 0 })
            expect(result.x).toBe(500)
            expect(result.y).toBe(500)
        })

        it('X方向の正座標が右に移動する', () => {
            const result = service.worldToScreen({ x: 1, y: 0, z: 0 })
            expect(result.x).toBe(550) // 500 + 1*50
            expect(result.y).toBe(500)
        })

        it('Z方向の正座標が上に移動する（Y反転）', () => {
            const result = service.worldToScreen({ x: 0, y: 0, z: 1 })
            expect(result.x).toBe(500)
            expect(result.y).toBe(450) // 500 - 1*50
        })

        it('Y座標（高さ）は無視される', () => {
            const result = service.worldToScreen({ x: 0, y: 10, z: 0 })
            expect(result.x).toBe(500)
            expect(result.y).toBe(500)
        })

        it('複合座標が正しく変換される', () => {
            const result = service.worldToScreen({ x: 2, y: 5, z: 3 })
            expect(result.x).toBe(600) // 500 + 2*50
            expect(result.y).toBe(350) // 500 - 3*50
        })
    })

    describe('screenToWorld', () => {
        it('キャンバス中央が原点(0,0,0)に変換される', () => {
            const result = service.screenToWorld({ x: 500, y: 500 })
            expect(result.x).toBeCloseTo(0)
            expect(result.y).toBeCloseTo(0)
            expect(result.z).toBeCloseTo(0)
        })

        it('右方向がX正方向に変換される', () => {
            const result = service.screenToWorld({ x: 550, y: 500 })
            expect(result.x).toBeCloseTo(1)
            expect(result.z).toBeCloseTo(0)
        })

        it('上方向がZ正方向に変換される', () => {
            const result = service.screenToWorld({ x: 500, y: 450 })
            expect(result.x).toBe(0)
            expect(result.z).toBe(1)
        })

        it('高さを指定できる', () => {
            const result = service.screenToWorld({ x: 500, y: 500 }, 5)
            expect(result.y).toBe(5)
        })
    })

    describe('metersToPixels / pixelsToMeters', () => {
        it('1メートルが50ピクセルに変換される', () => {
            expect(service.metersToPixels(1)).toBe(50)
        })

        it('50ピクセルが1メートルに変換される', () => {
            expect(service.pixelsToMeters(50)).toBe(1)
        })

        it('往復変換で元の値に戻る', () => {
            const original = 3.5
            const pixels = service.metersToPixels(original)
            const meters = service.pixelsToMeters(pixels)
            expect(meters).toBe(original)
        })
    })

    describe('setScale / getScale', () => {
        it('スケールを取得できる', () => {
            expect(service.getScale()).toBe(50)
        })

        it('スケールを変更できる', () => {
            service.setScale(100)
            expect(service.getScale()).toBe(100)
            expect(service.metersToPixels(1)).toBe(100)
        })
    })

    describe('setOrigin', () => {
        it('原点を変更できる', () => {
            service.setOrigin(100, 200)
            const result = service.worldToScreen({ x: 0, y: 0, z: 0 })
            expect(result.x).toBe(100)
            expect(result.y).toBe(200)
        })
    })

    describe('worldToThree / threeToWorld', () => {
        it('座標がそのまま渡される（同一座標系）', () => {
            const point = { x: 1, y: 2, z: 3 }
            const threePoint = service.worldToThree(point)
            expect(threePoint).toEqual(point)
        })

        it('Three.js座標がWorldに戻る', () => {
            const point = { x: 5, y: 10, z: 15 }
            const worldPoint = service.threeToWorld(point)
            expect(worldPoint).toEqual(point)
        })
    })
})
