import { create } from 'zustand';

type View = 'scan' | 'inventory' | 'live-count';

type Workspace = {
  kitId: string | null;
  view: View;
  batchId: string | null;
  openKit: (id: string) => void;
  openBatch: (id: string | null) => void;
  show: (view: View) => void;
};

export const useWorkspace = create<Workspace>((set) => ({
  kitId: sessionStorage.getItem('via4lego-kit'),
  view: 'scan',
  batchId: null,
  openKit: (id) => {
    sessionStorage.setItem('via4lego-kit', id);
    set({ kitId: id, view: 'scan', batchId: null });
  },
  openBatch: (id) => set({ batchId: id, view: 'scan' }),
  show: (view) => set({ view }),
}));
