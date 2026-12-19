import type { CSSProperties } from 'react';
import { Icon } from './Icon';
import { sourceKindIcon, sourceKindLabel } from '../utils/sourceColors';

interface SourceBadgeProps {
  sourceId: string;
  label?: string;
  kind?: string | null;
  color: string;
  tooltip?: string;
  active?: boolean;
  onClick?: () => void;
  className?: string;
}

export function SourceBadge({
  sourceId,
  label,
  kind,
  color,
  tooltip,
  active = false,
  onClick,
  className = '',
}: SourceBadgeProps) {
  const displayName = label || sourceId;
  const baseTooltip = tooltip || `${sourceKindLabel(kind)} · ${sourceId}`;
  const fullTooltip = onClick
    ? `${baseTooltip} — Cliquer pour ${active ? 'retirer du' : 'filtrer sur ce'} filtre`
    : baseTooltip;
  const style = { '--source-color': color } as CSSProperties;
  const baseClass =
    'source-badge inline-flex items-center gap-1.5 max-w-full px-2 py-0.5 rounded-full border font-label text-label-sm leading-none transition-colors duration-100';

  const content = (
    <>
      <span
        aria-hidden="true"
        className="w-2 h-2 rounded-full shrink-0"
        style={{ backgroundColor: color }}
      />
      <Icon name={sourceKindIcon(kind)} size={12} className="shrink-0 opacity-85" />
      <span className="truncate max-w-[140px]">{displayName}</span>
    </>
  );

  if (onClick) {
    return (
      <button
        type="button"
        data-source-color={color}
        style={style}
        title={fullTooltip}
        aria-pressed={active}
        aria-label={`Filtrer par source ${displayName}`}
        onClick={(event) => {
          event.stopPropagation();
          onClick();
        }}
        className={`${baseClass} cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-light-primary ${className}`}
      >
        {content}
      </button>
    );
  }

  return (
    <span
      data-source-color={color}
      style={style}
      title={fullTooltip}
      className={`${baseClass} ${className}`}
    >
      {content}
    </span>
  );
}
