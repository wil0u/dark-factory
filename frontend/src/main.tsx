import '@fontsource/commissioner/400.css';
import '@fontsource/commissioner/500.css';
import '@fontsource/commissioner/600.css';
import '@fontsource/red-hat-display/500.css';
import '@fontsource/red-hat-display/600.css';
import '@fontsource/red-hat-display/700.css';
import '@fontsource/red-hat-mono/400.css';
import '@fontsource/red-hat-mono/500.css';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import { authenticate } from './api';
import './index.css';

const root = createRoot(document.getElementById('root')!);

authenticate()
  .then(() =>
    root.render(
      <StrictMode>
        <App />
      </StrictMode>
    )
  )
  .catch((error) =>
    root.render(
      <main className="max-w-xl mx-auto mt-[15vh] p-gutter-xl flex flex-col gap-gutter-md">
        <span className="font-mono text-mono-xs text-light-primary tracking-wider uppercase">Dark Factory</span>
        <h1 className="font-headline text-headline-lg text-light-on-surface">Connexion locale requise</h1>
        <p className="font-body text-body-md text-light-on-surface-variant">{error.message}</p>
        <p className="font-body text-body-md text-light-on-surface-variant">
          Utilisez le lien fourni au démarrage ou rouvrez l&apos;application desktop.
        </p>
      </main>
    )
  );
