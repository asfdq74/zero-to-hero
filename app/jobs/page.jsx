import JobsView from "../../components/JobsView.jsx";

export const metadata = {
  title: "任务中心 | 文字实验室",
  description: "查看批量中文分析任务进度并导出脱敏结果",
};

export default function Page() {
  return <JobsView />;
}
