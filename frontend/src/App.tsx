import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { InterviewPage } from './pages/InterviewPage';
import { DiscussionsPage } from './pages/DiscussionsPage';

export const App: React.FC = () => {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<InterviewPage />} />
        <Route path="/discussions" element={<DiscussionsPage />} />
        <Route path="/discussions/:sessionId" element={<DiscussionsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
};

export default App;
