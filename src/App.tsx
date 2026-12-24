import { SourceDocsView } from './components/SourceDocsView';

export default function App() {
  return (
    <div className="min-h-screen flex flex-col bg-slate-50 text-slate-900">
      <header className="bg-white border-b border-slate-200">
        <div className="max-w-[1400px] mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-8">
          <span className="text-lg font-bold tracking-tight text-slate-900 font-display whitespace-nowrap shrink-0">
            PayVerify
          </span>
          <span className="text-xs font-medium text-slate-600 truncate">
            Headless Python Telegram Bot + Android SMS Reader (No Web Dashboard in Production)
          </span>
        </div>
      </header>

      <main className="flex-1 max-w-[1400px] w-full mx-auto px-4 sm:px-6 py-6">
        <SourceDocsView />
      </main>
    </div>
  );
}
