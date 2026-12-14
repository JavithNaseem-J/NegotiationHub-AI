import { createRoot } from 'react-dom/client';
import { App } from './App';
import './styles/specular-tailwind.css';
import './styles/hero.css';
import './styles/showcase.css';
import './styles/obsidian.css';
import './styles/uiverse-controls.css';
import './styles/cinematic.css';
import './styles/problem-scrub.css';

const root = document.getElementById('root');
if (root) createRoot(root).render(<App />);
