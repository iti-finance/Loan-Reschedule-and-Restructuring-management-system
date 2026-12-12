import { IconButton, InputAdornment, TextField, Tooltip, type TextFieldProps } from '@mui/material';
import Visibility from '@mui/icons-material/Visibility';
import VisibilityOff from '@mui/icons-material/VisibilityOff';
import { forwardRef, useState } from 'react';

/** Password input with an eye icon that shows / hides the typed characters.
 *  Forwards its ref so react-hook-form's `register` works exactly as on a TextField. */
const PasswordField = forwardRef<HTMLInputElement, TextFieldProps>(function PasswordField({ InputProps, ...props }, ref) {
  const [visible, setVisible] = useState(false);
  const label = visible ? 'Hide password' : 'Show password';
  return (
    <TextField
      {...props}
      inputRef={ref}
      type={visible ? 'text' : 'password'}
      InputProps={{
        ...InputProps,
        endAdornment: (
          <InputAdornment position="end">
            <Tooltip title={label}>
              <IconButton aria-label={label} edge="end" size={props.size === 'small' ? 'small' : 'medium'}
                onClick={() => setVisible((v) => !v)} onMouseDown={(e) => e.preventDefault()}>
                {visible ? <VisibilityOff fontSize="small" /> : <Visibility fontSize="small" />}
              </IconButton>
            </Tooltip>
          </InputAdornment>
        ),
      }}
    />
  );
});

export default PasswordField;
