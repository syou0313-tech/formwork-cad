import React, { useState, useEffect, useRef } from 'react';

interface EditableCellProps {
    value: string | number | undefined;
    row: { index: number };
    column: { id: string };
    table?: unknown;
    updateData: (rowIndex: number, columnId: string, value: unknown) => void;
    editable?: boolean;
    type?: 'text' | 'number';
}

export const EditableCell: React.FC<EditableCellProps> = ({
    value: initialValue,
    row,
    column,
    updateData,
    editable = true,
    type = 'text',
}) => {
    const [value, setValue] = useState(initialValue);
    const [isEditing, setIsEditing] = useState(false);
    const inputRef = useRef<HTMLInputElement>(null);

    useEffect(() => {
        setValue(initialValue);
    }, [initialValue]);

    useEffect(() => {
        if (isEditing && inputRef.current) {
            inputRef.current.focus();
            inputRef.current.select();
        }
    }, [isEditing]);

    const onBlur = () => {
        setIsEditing(false);
        if (value !== initialValue) {
            updateData(row.index, column.id, value);
        }
    };

    const onKeyDown = (e: React.KeyboardEvent) => {
        if (e.key === 'Enter') {
            setIsEditing(false);
            if (value !== initialValue) {
                updateData(row.index, column.id, value);
            }
        } else if (e.key === 'Escape') {
            setIsEditing(false);
            setValue(initialValue);
        }
    };

    if (!editable) {
        return <span>{initialValue}</span>;
    }

    if (isEditing) {
        return (
            <input
                ref={inputRef}
                value={value}
                onChange={(e) => setValue(e.target.value)}
                onBlur={onBlur}
                onKeyDown={onKeyDown}
                type={type}
                title="値を編集"
                className="editable-cell-input"
            />
        );
    }

    return (
        <div
            className="editable-cell"
            onDoubleClick={() => setIsEditing(true)}
            title="ダブルクリックして編集"
        >
            {value}
        </div>
    );
};
