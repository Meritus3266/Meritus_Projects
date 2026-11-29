import { Link, useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { useAuth } from '../auth/AuthProvider';
import { api, ApiError } from '../lib/api';
import { formatDateTime } from '../lib/format';
import { useCategories, useNames, useUsers } from '../lib/queries';
import type { ReportItem } from '../lib/types';
import { Notice, Status } from '../components/ui';

const pickName = (item: { full_name: string }) => item.full_name;
const pickCategory = (item: { name: string }) => item.name;

export function ReportDetailPage() {
  const { id = '' } = useParams();
  const { profile } = useAuth();
  const isSupervisor = profile?.role === 'supervisor';

  const report = useQuery<ReportItem, ApiError>({
    queryKey: ['report', id],
    queryFn: () => api.getReport(id),
    retry: (count, error) => error.status !== 404 && count < 2,
  });
  const categoryName = useNames(useCategories().data, pickCategory);
  const agentName = useNames(useUsers(isSupervisor).data, pickName);

  const back = (
    <Link to="/reports" className="back">
      ‹ Reports
    </Link>
  );

  if (report.isPending) return <>{back}<p className="muted">Loading</p></>;
  if (report.error) {
    return (
      <>
        {back}
        <Notice kind="error">{report.error.status === 404 ? 'Report not found.' : report.error.message}</Notice>
      </>
    );
  }

  const data = report.data;
  return (
    <>
      {back}
      <header className="page-head">
        <h1>{categoryName.get(data.category_id) ?? 'Report'}</h1>
        <Status sentiment={data.sentiment} analysisStatus={data.analysis_status} />
      </header>
      <p className="row-meta detail-meta">
        <span>{formatDateTime(data.created_at)}</span>
        <span>{data.customer_phone_masked}</span>
        <span>{isSupervisor ? agentName.get(data.agent_id) : 'You'}</span>
      </p>
      <p className="report-body">{data.original_description}</p>
    </>
  );
}
