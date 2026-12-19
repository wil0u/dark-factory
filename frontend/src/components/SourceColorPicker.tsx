import { useEffect, useState, type CSSProperties } from 'react';
import { Icon } from './Icon';
import { SourceBadge } from './SourceBadge';
import {
  normalizeHexColor,
  SOURCE_COLOR_PALETTE,
  sourceKindLabel,
} from '../utils/sourceColors';

interface SourceColorPickerProps {
  value: string;
  onChange: (color: string) => void;
  previewLabel: string;
  previewKind?: string | null;
  disabled?: boolean;
  idPrefix?: string;
}

export function SourceColorPicker({
  value,
  onChange,
  previewLabel,
  previewKind,
  disabled = false,
  idPrefix = 'source-color',
}: SourceColorPickerProps) {
  const normalized = normalizeHexColor(value) ?? SOURCE_COLOR_PALETTE[0].hex;
  const [hexInput, setHexInput] = useState(normalized);
  const [invalidHex, setInvalidHex] = useState(false);

  useEffect(() => {
    setHexInput(normalized);
    setInvalidHex(false);
  }, [normalized]);

  const selectHex = (next: string) => {
    const valid = normalizeHexColor(next);
    if (!valid) return;
    setHexInput(valid);
    setInvalidHex(false);
    onChange(valid);
  };

  const handleTextChange = (raw: string) => {
    setHexInput(raw);
    const valid = normalizeHexColor(raw);
    if (valid) {
      setInvalidHex(false);
      onChange(valid);
    } else {
      setInvalidHex(raw.trim().length > 0);
    }
  };

  return (
    <div className="flex flex-col gap-gutter-sm">
      <div
        role="group"
        aria-label="Palette de couleurs de la source"
        className="flex flex-wrap items-center gap-gutter-xs"
      >
        {SOURCE_COLOR_PALETTE.map((swatch) => {
          const selected = normalized === swatch.hex;
          return (
            <button
              key={swatch.hex}
              type="button"
              disabled={disabled}
              aria-pressed={selected}
              aria-label={`Couleur ${swatch.label} (${swatch.hex})`}
              title={`${swatch.label} (${swatch.hex})`}
              onClick={() => selectHex(swatch.hex)}
              style={{ backgroundColor: swatch.hex }}
              className={`w-7 h-7 rounded-full inline-flex items-center justify-center border-2 transition-transform duration-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-light-primary disabled:opacity-50 ${
                selected
                  ? 'border-light-on-surface scale-110 shadow-sm'
                  : 'border-transparent hover:scale-105'
              }`}
            >
              {selected && <Icon name="check" size={14} className="text-white drop-shadow" />}
            </button>
          );
        })}
      </div>

      <div className="flex flex-wrap items-center gap-gutter-md">
        <div className="flex items-center gap-gutter-xs">
          <label
            htmlFor={`${idPrefix}-native`}
            className="font-label text-label-md text-light-on-surface-variant"
          >
            Couleur libre
          </label>
          <input
            id={`${idPrefix}-native`}
            type="color"
            disabled={disabled}
            value={normalized}
            onChange={(event) => selectHex(event.target.value)}
            className="w-8 h-8 rounded border border-light-outline-variant bg-light-surface-container-lowest p-0.5 cursor-pointer disabled:opacity-50"
          />
          <input
            id={`${idPrefix}-hex`}
            type="text"
            aria-label="Code couleur hexadécimal"
            aria-invalid={invalidHex || undefined}
            autoCapitalize="off"
            autoCorrect="off"
            autoComplete="off"
            spellCheck={false}
            disabled={disabled}
            value={hexInput}
            placeholder="#2563eb"
            maxLength={7}
            onChange={(event) => handleTextChange(event.target.value)}
            className="w-24 rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-sm py-1 font-mono text-mono-xs text-light-on-surface focus:border-light-primary focus:outline-none disabled:opacity-50"
          />
        </div>

        <div
          aria-label="Aperçu du badge de source"
          style={{ '--source-color': normalized } as CSSProperties}
          className="ticket-source-accent rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-sm py-1 flex items-center gap-gutter-sm"
        >
          <span className="font-label text-label-sm text-light-on-surface-variant">Aperçu</span>
          <SourceBadge
            sourceId={previewLabel || 'ma-source'}
            kind={previewKind}
            color={normalized}
            tooltip={`${sourceKindLabel(previewKind)} · ${previewLabel || 'ma-source'}`}
          />
        </div>
      </div>

      {invalidHex && (
        <span role="alert" className="font-body text-body-sm text-status-error-fg">
          Format attendu : code hexadécimal #RRGGBB (ex. #2563eb).
        </span>
      )}
    </div>
  );
}
