"use client";
import { use } from "react";
import { useInterfaceLanguage } from "@openclass/studio/contexts/interface-language-context";
import VisualLab from "@openclass/studio/visual-lab";

export default function Page({ searchParams }: { searchParams: Promise<{ example?: string }> }) {
  const { language } = useInterfaceLanguage();
  const zh = language === "zh-CN";
  return (
    <VisualLab
      lang={zh ? "zh" : "en"}
      initial={use(searchParams).example}
      instructions={zh
        ? "在本机调整示例并复制组件数据。打开工作台可导入带交互板书的 RIDOC 课程。"
        : "Edit an example locally or copy its data. Open the workspace to import a RIDOC lesson with interactive content."}
    />
  );
}
