import React from 'react';
import { createRoot } from 'react-dom/client';
import { authenticate } from './api';
import { App } from './App';
import './style.css';

const root = createRoot(document.getElementById('root')!);
authenticate().then(() => root.render(<React.StrictMode><App /></React.StrictMode>)).catch(error =>
  root.render(<main className="login-error"><p className="eyebrow">DARK FACTORY</p><h1>Connexion locale requise</h1>
    <p>{error.message}</p><p>Utilisez le lien fourni au démarrage ou rouvrez l’application desktop.</p></main>));
