import { lazy, Suspense, useEffect, useState } from 'react';
import { ProjectsPage } from './pages/ProjectsPage';
import { projectsApi } from './services/api';
import type { Project } from './types';

const WorkspacePage = lazy(() =>
  import('./pages/WorkspacePage').then((module) => ({
    default: module.WorkspacePage,
  })),
);

export default function App() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [activeProject, setActiveProject] = useState<Project | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function loadProjects() {
    setLoading(true);
    setError(null);
    try {
      setProjects(await projectsApi.list());
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to load projects.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadProjects();
  }, []);

  async function openProject(project: Project) {
    setError(null);
    try {
      setActiveProject(await projectsApi.get(project.id));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to open project.');
    }
  }

  async function createProject(name: string) {
    const project = await projectsApi.create({ name });
    setProjects((current) => [project, ...current]);
    setActiveProject(project);
  }

  async function deleteProject(project: Project) {
    await projectsApi.remove(project.id);
    setProjects((current) => current.filter(({ id }) => id !== project.id));
  }

  if (activeProject) {
    return (
      <Suspense
        fallback={
          <div className="flex h-screen items-center justify-center bg-[#090b0e] text-sm text-slate-500">
            Loading simulation workspace…
          </div>
        }
      >
        <WorkspacePage
          project={activeProject}
          onBack={() => {
            setActiveProject(null);
            void loadProjects();
          }}
          onProjectUpdate={setActiveProject}
        />
      </Suspense>
    );
  }

  return (
    <ProjectsPage
      projects={projects}
      loading={loading}
      error={error}
      onRefresh={loadProjects}
      onCreate={createProject}
      onOpen={openProject}
      onDelete={deleteProject}
    />
  );
}
