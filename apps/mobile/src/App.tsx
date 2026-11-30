import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import Login from './pages/Login';
import Assignments from './pages/Assignments';
import Room from './pages/Room';
import Scanner from './pages/Scanner';
import Confirmation from './pages/Confirmation';

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Login />} />
        <Route path="/assignments" element={<Assignments />} />
        <Route path="/room" element={<Room />} />
        <Route path="/scanner" element={<Scanner />} />
        <Route path="/confirmation" element={<Confirmation />} />
        <Route path="*" element={<Navigate to="/" />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;
