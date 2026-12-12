import { useRef } from 'react';
import { Autocomplete, Checkbox, Divider, TextField, createFilterOptions, type SxProps, type Theme } from '@mui/material';

const ALL = '__all__';
type Opt<T> = T | typeof ALL;

/**
 * Multi-select dropdown with a tick box on every option and a "Select all" row.
 * The list stays open while ticking; "Select all" applies to what the search currently shows.
 */
export default function MultiPick<T>({ label, options, value, onChange, getLabel, getKey, empty = 'Any', disabled, sx }: {
  label: string; options: T[]; value: T[]; onChange: (v: T[]) => void;
  getLabel: (o: T) => string; getKey: (o: T) => string | number;
  /** Placeholder while nothing is picked. */
  empty?: string; disabled?: boolean; sx?: SxProps<Theme>;
}) {
  const filter = createFilterOptions<T>({ stringify: getLabel });
  const picked = new Set(value.map(getKey));
  const shownRef = useRef<T[]>(options);   // the options the current search shows, for "Select all"

  return (
    <Autocomplete<Opt<T>, true, false, false>
      multiple size="small" disableCloseOnSelect limitTags={2} disabled={disabled}
      options={options.length ? [ALL, ...options] : []}
      value={value}
      getOptionLabel={(o) => (o === ALL ? 'Select all' : getLabel(o as T))}
      isOptionEqualToValue={(a, b) => (a === ALL || b === ALL ? a === b : getKey(a as T) === getKey(b as T))}
      filterOptions={(opts, state) => {
        shownRef.current = filter(opts.filter((o) => o !== ALL) as T[], state);
        return shownRef.current.length ? [ALL, ...shownRef.current] : [];
      }}
      onChange={(_, v, __, details) => {
        if (details?.option === ALL) {
          const allOn = shownRef.current.every((o) => picked.has(getKey(o)));
          const shownKeys = new Set(shownRef.current.map(getKey));
          onChange(allOn
            ? value.filter((o) => !shownKeys.has(getKey(o)))
            : [...value, ...shownRef.current.filter((o) => !picked.has(getKey(o)))]);
        } else {
          onChange(v.filter((o) => o !== ALL) as T[]);
        }
      }}
      renderOption={(props, o, { selected }) => {
        const { key, ...rest } = props as typeof props & { key: string };
        if (o === ALL) {
          const n = shownRef.current.filter((x) => picked.has(getKey(x))).length;
          return [
            <li key={key} {...rest} style={{ fontWeight: 600 }}>
              <Checkbox size="small" sx={{ p: 0.5, mr: 1 }} checked={n > 0 && n === shownRef.current.length}
                indeterminate={n > 0 && n < shownRef.current.length} />
              Select all ({shownRef.current.length})
            </li>,
            <Divider key={`${key}-div`} component="li" />,
          ];
        }
        return (
          <li key={key} {...rest}>
            <Checkbox size="small" sx={{ p: 0.5, mr: 1 }} checked={selected} />
            {getLabel(o as T)}
          </li>
        );
      }}
      // the list may be wider than the box, so long names (products, schemes) stay on one line
      slotProps={{ popper: { placement: 'bottom-start', sx: { minWidth: 300 } } }}
      renderInput={(p) => <TextField {...p} label={label} placeholder={disabled ? empty : value.length ? '' : 'Type to search'} />}
      sx={sx}
    />
  );
}

/**
 * MultiPick over [value, label] pairs whose selection is one comma-separated string ("A,B"), the form list
 * filters keep in state and send to the API. '' = nothing picked (all). Values not among the options stay listed.
 */
export function CsvPick({ label, options, value, onChange, empty = 'All', disabled, sx }: {
  label: string; options: [string, string][]; value: string; onChange: (v: string) => void;
  empty?: string; disabled?: boolean; sx?: SxProps<Theme>;
}) {
  const picked = value ? value.split(',').filter(Boolean) : [];
  const all: [string, string][] = [...options,
    ...picked.filter((v) => !options.some(([o]) => o === v)).map((v) => [v, v] as [string, string])];
  return (
    <MultiPick label={label} options={all} value={all.filter(([v]) => picked.includes(v))}
      getLabel={([, l]) => l} getKey={([v]) => v} empty={empty} disabled={disabled} sx={sx}
      onChange={(sel) => onChange(sel.map(([v]) => v).join(','))} />
  );
}
