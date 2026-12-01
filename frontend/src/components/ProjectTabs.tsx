import { Link, useParams } from 'react-router-dom';
import { Tabs } from 'antd';
import { PROJECT_NAV_ITEMS } from './AppLayout';

export function ProjectTabs({ active }: { active: string }) {
  const { id } = useParams();
  return (
    <Tabs
      className="project-tabs"
      activeKey={active}
      items={PROJECT_NAV_ITEMS.map((item) => ({
        key: item.key,
        label: <Link to={`/projects/${id}${item.path}`}>{item.label}</Link>,
      }))}
    />
  );
}
