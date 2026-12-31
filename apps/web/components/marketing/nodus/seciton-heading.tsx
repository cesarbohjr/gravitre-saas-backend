import React from "react";
import { cn } from "@/lib/utils";

export const SectionHeading = ({
  children,
  className,
  as: Heading = "h2",
}: {
  children: React.ReactNode;
  className?: string;
  as?: "h1" | "h2";
}) => {
  return (
    <Heading
      className={cn(
        "text-charcoal-700 text-center text-2xl font-medium tracking-tight md:text-3xl lg:text-4xl",
        className,
      )}
    >
      {children}
    </Heading>
  );
};
