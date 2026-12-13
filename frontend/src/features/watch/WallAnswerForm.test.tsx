import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { WallAnswerForm } from './WallAnswerForm';

vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: (select: (store: unknown) => unknown) => select({
        currentProject: { id: 'p', floors: [{ id: 'f', name: '1階' }] },
    }),
}));
vi.mock('@/features/face-classes/useFaceClasses', () => ({
    useFaceClasses: () => ({ status: 'ready', classes: [] }),
}));

function enter(row: number, field: string, value: string) {
    const input = screen.getByLabelText(`${row} 行目の${field}（mm）`);
    fireEvent.change(input, { target: { value } });
    return input;
}

it('保存先で変更できる長さの上限は案内し、質問自体の上限を超えたら止める', () => {
    render(<WallAnswerForm floorIds={['f']} disabled={false} onDirty={vi.fn()} onCreate={vi.fn()} />);
    enter(1, '高さ', '300');
    enter(1, '厚さ', '120');
    enter(1, '長さ', '200m');
    expect(screen.queryByText(/標準上限/)).toBeNull();
    enter(1, '長さ', '200.0001m');
    expect(screen.getByText(/標準上限/)).toBeInTheDocument();
    expect(screen.getByTestId('watch-walls-create')).toBeEnabled();
    enter(1, '長さ', '2000.0001m');
    expect(screen.getByTestId('watch-walls-create')).toBeDisabled();
});

it('平面の長辺が厚さだと、該当行を案内し正しい行もまとめて仮配置しない', () => {
    const create = vi.fn();
    render(<WallAnswerForm floorIds={['f']} disabled={false} onDirty={vi.fn()} onCreate={create} />);
    enter(1, '長さ', '１０，０００．１');
    enter(1, '高さ', '300.1');
    enter(1, '厚さ', '120.1');
    fireEvent.click(screen.getByRole('button', { name: '行を足す' }));
    const length = enter(2, '長さ', '0.1m');
    const height = enter(2, '高さ', '1000');
    const thickness = enter(2, '厚さ', '300');
    const button = screen.getByTestId('watch-walls-create');
    const warning = screen.getByRole('alert');
    expect(warning).toHaveTextContent('2 行目の長さが厚さより短くなっています。長さと厚さの入力欄と単位を確認してください。');
    for (const field of [length, thickness]) {
        expect(field).toHaveAttribute('aria-invalid', 'true');
        expect(field).toHaveAttribute('aria-describedby', warning.id);
    }
    expect(height).toHaveAttribute('aria-invalid', 'false');
    expect(screen.queryByText('0.20㎡')).toBeNull();
    expect(button).toBeDisabled();
    fireEvent.click(button);
    expect(create).not.toHaveBeenCalled();

    // 0.1mm差の逆転も黙って丸めない。長さと厚さが同じ正方形は許可する。
    enter(2, '長さ', '299.9');
    expect(button).toBeDisabled();
    enter(2, '長さ', '０．３ｍ');
    expect(screen.queryByRole('alert')).toBeNull();
    expect(length).toHaveAttribute('aria-invalid', 'false');
    expect(thickness).toHaveAttribute('aria-invalid', 'false');
    expect(button).toBeEnabled();
    expect(button).toHaveTextContent('参考 6.60㎡');
    fireEvent.click(button);
    expect(create).toHaveBeenCalledWith([
        { name: '腰壁', floor_id: 'f', length_m: 10.0001, height_m: 0.3001, thickness_m: 0.1201 },
        { name: '立上り', floor_id: 'f', length_m: 0.3, height_m: 1, thickness_m: 0.3 },
    ]);
});
